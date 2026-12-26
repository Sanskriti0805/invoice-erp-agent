# Runbook

What to do when the alarm fires. Written from the drills in [`eval/drills.py`](../eval/drills.py),
so every "what you will see" below is something that actually appeared.

Commands assume the chart is installed as release `demo`. Replace `demo` with your release name.

## First: nothing is being lost

Every invoice is written to the queue before anything else happens to it. While the ERP or the
model is down, invoices **wait**; they are not dropped and not half-posted. The agent keeps
accepting new ones. So the first minute of any incident can be spent looking, not rushing.

```bash
kubectl port-forward svc/demo-invoice-agent 8080:8080 &
curl -s http://127.0.0.1:8080/health          # which check is red, and why
curl -s http://127.0.0.1:8080/invoices?status=waiting
kubectl logs deploy/demo-invoice-agent-watchdog --tail 20     # ALERT / RECOVERED lines
kubectl logs deploy/demo-invoice-agent --tail 50              # one JSON line per event
```

`/health` answers 200 only when the ERP, the model and the queue are all fine. Its body names
the failing check. `/live` only says the process is running; do not read it as "working".

## Alarm: `erp` check is red

| The error says | What it means | What to do |
|---|---|---|
| `unreachable` / connection refused | Odoo's pod is down, restarting, or not ready. This is also what a stopped **database** looks like from here: Odoo stops passing its readiness check and drops out of the service. | `kubectl get pods`; then `kubectl logs deploy/demo-invoice-agent-odoo --tail 30`. "Connection to the database failed" means look at the database pod, not at Odoo. |
| `401` / `403`, or "the API key has not been issued yet" | The agent's API key is missing, expired (Odoo keys last 90 days at most) or revoked. | Issue a new key for the `ap-agent` user and put it in the Secret `demo-invoice-agent-api-key`. The agent re-reads the mounted key by itself within about a minute; no restart. |
| `5xx` with a Python error name | Odoo is up but failing. | Read Odoo's log for the traceback. Invoices wait meanwhile. |

Recovery needs no action on the agent: it checks every five seconds while invoices are waiting
and carries on by itself. Confirm with `RECOVERED` in the watchdog log and `waiting` going to 0.

## Alarm: `model` check is red

| The error says | What it means | What to do |
|---|---|---|
| `ConnectionError` | The model server cannot be reached. On a laptop cluster: Ollama is not running. | Start it. Nothing is written to the ERP while the model is down. |
| `model(s) not loaded on the server: [...]` | The server is up but does not have a model this install is configured to use. | `ollama pull <name>`, or correct `model.text` / `model.vision` / `model.ocr` in the chart values. |
| (Bedrock) `AccessDenied`, `Throttling` | The instance role may not invoke that model, or the account is being rate limited. | Check the role's policy lists that exact model; for throttling, wait: invoices queue. |

## Alarm: `queue` check is red

| The error says | What it means | What to do |
|---|---|---|
| `N invoice(s) failed and need a person` | The ERP was healthy and still refused this invoice three times, so it was set aside to keep the queue moving. | `curl -s "http://127.0.0.1:8080/invoices?status=failed"`, read `last_error`. Fix the cause, then `curl -X POST http://127.0.0.1:8080/invoices/<id>/retry`. The alarm clears when no invoice is in `failed`. |
| `an invoice has been unfinished for N s` | Something has been waiting longer than ten minutes. Usually one of the alarms above has been red that long. | Fix that alarm. If everything else is green, read the agent log for that item id. |

## Alarm: "no answer from the service"

The agent's own pod is down or restarting. Kubernetes restarts it; on start-up it takes back
whatever invoice it was in the middle of and finishes it. If a draft bill had already been
created for that invoice, it is found by its marker and completed, not created a second time.

```bash
kubectl get pods -l app.kubernetes.io/component=agent
kubectl describe pod -l app.kubernetes.io/component=agent | tail -20
```

## A held invoice is not an incident

`held` is the agent doing its job: a draft bill is waiting in Odoo with the reasons written on
it and a to-do for the reviewer. Those are handled in Odoo, not here.

## Routine

- **Upgrade the agent:** build and load the new image, bump `image.tag`, `helm upgrade`. Only
  the agent and the watchdog restart. Invoices that arrive during the few seconds it is down
  are refused by the service address; the sender must retry (see "Not covered").
- **Where the numbers are:** `GET /metrics` (received, finished by status, retries by
  dependency, queue depth, oldest unfinished age).
- **Reset the demo data:** `bash deploy/kind/reset.sh`.

## Not covered, and not yet exercised

- Rotating the API key before it expires has been designed for (the key is read from a mounted
  file each time the client is rebuilt) but never actually done on a running install.
- There is one copy of the agent. While its pod restarts, nothing is listening for new
  invoices for a few seconds.
- No backup or restore of the queue volume has been tested.
- The alarm goes to a log line and an optional webhook. Nobody is paged.
