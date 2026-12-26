"""Break things on purpose in the local cluster and measure what happens.

    python -m eval.drills [erp_down] [db_paused] [agent_killed] [model_down]

Each drill starts from a freshly reset cluster and uses the ten practice invoices, never the
measured set. For each one it records: how long until the alarm fired, whether any invoice was
lost, and whether any invoice ended up in the ERP twice. Raw results go to
results/project-2/drills.json.

Needs: the kind cluster with the chart installed as release "demo", and port 8080 forwarded
(see deploy/kind/README.md). The script forwards Odoo's port itself to count bills.
"""
import base64
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
REL = "demo"
N = f"{REL}-invoice-agent"
AGENT = "http://127.0.0.1:8080"
ODOO = "http://127.0.0.1:18069"
FINAL = ("posted", "held", "failed")
WATCH_INTERVAL = 15                                     # the chart's watchdog.intervalSeconds
TRUTH = {t["id"]: t for t in json.loads((ROOT / "testset" / "truth.json").read_text("utf-8")) if t["split"] == "practice"}
ORDER = sorted(TRUTH)


def kubectl(*args: str, check: bool = True) -> str:
    r = subprocess.run(["kubectl", "--context", "kind-invoice-agent", *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {r.stderr.strip()[:300]}")
    return r.stdout


def reset() -> None:
    """Same steps as deploy/kind/reset.sh, in Python so it also runs where `bash` is not Git Bash."""
    def sql(q: str) -> str:
        return kubectl("exec", f"{N}-db-0", "--", "psql", "-U", "odoo", "-d", "postgres", "-Atc", q).strip()
    kubectl("exec", f"deploy/{N}", "--", "sh", "-c", "rm -f /data/queue.sqlite3* /data/inbox/*", check=False)
    kubectl("scale", f"deploy/{N}", f"deploy/{N}-odoo", "--replicas=0")
    kubectl("wait", "--for=delete", "pod", "-l",
            f"app.kubernetes.io/instance={REL},app.kubernetes.io/component in (odoo,agent)", "--timeout=90s", check=False)
    sql("select pg_terminate_backend(pid) from pg_stat_activity where datname in ('invoice_agent','invoice_agent_seeded')")
    if sql("select 1 from pg_database where datname='invoice_agent_seeded'") != "1":
        raise RuntimeError("no snapshot yet: run deploy/kind/reset.sh once on a freshly installed release")
    sql("drop database invoice_agent")
    sql("create database invoice_agent template invoice_agent_seeded")
    kubectl("scale", f"deploy/{N}", f"deploy/{N}-odoo", "--replicas=1")
    kubectl("rollout", "status", f"deploy/{N}-odoo", "--timeout=180s")
    kubectl("rollout", "status", f"deploy/{N}", "--timeout=120s")
    wait_healthy(180)
    settle_alarm()


def settle_alarm(timeout: float = 120) -> None:
    """The reset itself takes the agent down, which trips the alarm. Wait until the watchdog has
    seen the service healthy again, so the next alert it raises belongs to the drill."""
    t0 = time.time()
    time.sleep(WATCH_INTERVAL + 3)
    while time.time() - t0 < timeout:
        recent = watchdog_events(time.time() - 2 * WATCH_INTERVAL - 5)
        if not any(e.get("event") in ("unhealthy", "ALERT") for e in recent):
            return
        time.sleep(3)
    raise RuntimeError("the alarm did not settle after the reset")


def odoo_own_health(timeout: int = 45) -> str:
    """Odoo's own "am I up" page, asked from inside its pod."""
    t0 = time.time()
    out = kubectl("exec", f"deploy/{N}-odoo", "--", "python3", "-c",
                  f"import urllib.request as u;r=u.urlopen('http://127.0.0.1:8069/web/health',timeout={timeout});"
                  "print(r.status,r.read().decode())", check=False).strip()
    return f"{out or 'no answer'} (answered in {round(time.time() - t0, 1)} s)"


def wait_healthy(timeout: float) -> float:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if health()[0] == 200:
            return time.time() - t0
        time.sleep(2)
    raise RuntimeError("the service did not become healthy")


def health() -> tuple[int, dict]:
    try:
        r = requests.get(f"{AGENT}/health", timeout=15)
        return r.status_code, r.json()
    except (requests.RequestException, ValueError):
        return 0, {}


def live() -> int:
    try:
        return requests.get(f"{AGENT}/live", timeout=5).status_code
    except requests.RequestException:
        return 0


def put(inv_id: str) -> str | None:
    """Hand in one practice invoice. Retries for a while: the agent pod may be restarting."""
    data = (ROOT / TRUTH[inv_id]["file"]).read_bytes()
    for _ in range(60):
        try:
            r = requests.put(f"{AGENT}/invoices/{inv_id}.pdf", data=data, timeout=15)
            if r.status_code == 202:
                return r.json()["id"]
        except requests.RequestException:
            pass
        time.sleep(1)
    return None


def item(item_id: str) -> dict:
    for _ in range(60):
        try:
            return requests.get(f"{AGENT}/invoices/{item_id}", params={"full": "true"}, timeout=15).json()
        except (requests.RequestException, ValueError):
            time.sleep(1)
    return {"status": "unknown"}


def wait_final(ids: dict[str, str], timeout: float) -> tuple[dict[str, dict], float]:
    t0, out = time.time(), {}
    while time.time() - t0 < timeout:
        out = {k: item(v) for k, v in ids.items()}
        if all(i.get("status") in FINAL for i in out.values()):
            break
        time.sleep(2)
    return out, time.time() - t0


def watchdog_events(since_epoch: float) -> list[dict]:
    since = datetime.fromtimestamp(since_epoch - 1, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for line in kubectl("logs", f"deploy/{N}-watchdog", f"--since-time={since}", check=False).splitlines():
        try:
            e = json.loads(line)
            if e.get("epoch", 0) >= since_epoch:
                out.append(e)
        except ValueError:
            pass
    return out


def first_event(events: list[dict], name: str, after: float) -> float | None:
    hits = [e["epoch"] for e in events if e.get("event") == name and e["epoch"] >= after]
    return round(min(hits) - after, 1) if hits else None


class OdooView:
    """Read-only look into the cluster's Odoo, to count what really got posted."""

    def __init__(self):
        self.pf = subprocess.Popen(["kubectl", "--context", "kind-invoice-agent", "port-forward",
                                    f"svc/{N}-odoo", "18069:8069"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        key = base64.b64decode(kubectl("get", "secret", f"{N}-api-key", "-o", "jsonpath={.data.api-key}")).decode()
        self.headers = {"Authorization": f"bearer {key}", "X-Odoo-Database": "invoice_agent"}
        time.sleep(3)

    def bills(self, domain=None) -> list[dict]:
        for _ in range(30):
            try:
                r = requests.post(f"{ODOO}/json/2/account.move/search_read", headers=self.headers, timeout=20, json={
                    "domain": [["move_type", "=", "in_invoice"]] + (domain or []),
                    "fields": ["name", "state", "ref", "narration"]})
                if r.status_code == 200:
                    return r.json()
            except requests.RequestException:
                pass
            time.sleep(2)
            if self.pf.poll() is not None:              # the forward died with the Odoo pod: start it again
                self.pf = subprocess.Popen(["kubectl", "--context", "kind-invoice-agent", "port-forward",
                                            f"svc/{N}-odoo", "18069:8069"], stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL)
        raise RuntimeError("could not read bills from Odoo")

    def close(self):
        self.pf.terminate()


def tally(items: dict[str, dict], odoo: OdooView) -> dict:
    """Lost, doubled, and whether each invoice ended as the answer file expects."""
    bills = odoo.bills()
    per_number: dict[str, int] = {}
    for b in bills:
        if b["ref"]:
            per_number[b["ref"]] = per_number.get(b["ref"], 0) + 1
    numbers = {TRUTH[k]["fields"]["invoice_number"] for k in items}
    as_expected = sum(i.get("decision") == TRUTH[k]["expected_decision"] for k, i in items.items())
    return {
        "invoices_sent": len(items),
        "invoices_final": sum(i.get("status") in FINAL for i in items.values()),
        "invoices_lost": sum(i.get("status") not in FINAL for i in items.values()),
        "decisions_as_expected": as_expected,
        "bills_in_erp": len(bills),
        "invoice_numbers_with_more_than_one_bill": sorted(n for n in numbers if per_number.get(n, 0) > 1),
        "statuses": {k: f"{i.get('status')} (attempts {i.get('attempts')})" for k, i in items.items()},
        "failed_details": {k: (i.get("result") or {}).get("errors") or i.get("last_error")
                           for k, i in items.items() if i.get("status") == "failed"},
    }


# ------------------------------------------------------------------------------------------
def erp_down(odoo: OdooView) -> dict:
    """Odoo goes away while ten invoices arrive, and comes back 90 seconds later."""
    reset()
    t0 = time.time()
    kubectl("scale", f"deploy/{N}-odoo", "--replicas=0")
    ids = {k: put(k) for k in ORDER}
    time.sleep(max(0, 90 - (time.time() - t0)))
    during = {"health_status": health()[0], "live_status": live(),
              "queue": requests.get(f"{AGENT}/health", timeout=15).json()["checks"].get("queue")}
    t1 = time.time()
    kubectl("scale", f"deploy/{N}-odoo", "--replicas=1")
    items, _ = wait_final(ids, 600)
    t2 = time.time()
    time.sleep(35)
    ev = watchdog_events(t0)
    return {"outage_seconds": round(t1 - t0), "during_outage": during,
            "alarm_fired_after_seconds": first_event(ev, "ALERT", t0),
            "all_invoices_final_after_recovery_seconds": round(t2 - t1),
            "alarm_cleared_after_recovery_seconds": first_event(ev, "RECOVERED", t1), **tally(items, odoo)}


def db_paused(odoo: OdooView) -> dict:
    """The database stops but the Odoo web process stays up: pages load, data calls fail."""
    reset()
    t0 = time.time()
    kubectl("scale", f"statefulset/{N}-db", "--replicas=0")
    ids = {k: put(k) for k in ORDER[:3]}
    time.sleep(60)
    shallow = odoo_own_health()
    odoo_pod = kubectl("get", "pods", "-l", f"app.kubernetes.io/instance={REL},app.kubernetes.io/component=odoo",
                       "--no-headers", check=False).split()[1:3]
    code, body = health()
    during = {"odoo_own_health_page": shallow, "odoo_pod_ready_and_status": odoo_pod,
              "agent_live": live(), "agent_health": code,
              "agent_health_erp_error": body.get("checks", {}).get("erp", {}).get("error", "")[:160]}
    t1 = time.time()
    kubectl("scale", f"statefulset/{N}-db", "--replicas=1")
    items, _ = wait_final(ids, 600)
    t2 = time.time()
    time.sleep(35)
    ev = watchdog_events(t0)
    return {"outage_seconds": round(t1 - t0), "during_outage": during,
            "alarm_fired_after_seconds": first_event(ev, "ALERT", t0),
            "all_invoices_final_after_recovery_seconds": round(t2 - t1),
            "alarm_cleared_after_recovery_seconds": first_event(ev, "RECOVERED", t1), **tally(items, odoo)}


def agent_killed(odoo: OdooView, trials: int = 6) -> dict:
    """Kill the agent's pod without warning while it is working on an invoice. Six times."""
    rng, out = random.Random(7), []
    for n in range(trials):
        reset()
        inv = "P02"                                     # a clean invoice: it must end up posted exactly once
        delay = round(rng.uniform(1.0, 7.5), 1)         # somewhere between "just started" and "nearly done"
        item_id = put(inv)
        time.sleep(delay)
        before = item(item_id).get("status")
        marker = f"invoice-agent item {item_id}"
        draft_existed = any(marker in (b["narration"] or "") for b in odoo.bills())
        t0 = time.time()
        kubectl("delete", "pod", "-l", f"app.kubernetes.io/instance={REL},app.kubernetes.io/component=agent",
                "--grace-period=0", "--force", check=False)
        items, _ = wait_final({inv: item_id}, 300)
        t1 = time.time()
        number = TRUTH[inv]["fields"]["invoice_number"]
        bills = odoo.bills([["ref", "=", number]])
        out.append({"killed_after_seconds": delay, "status_when_killed": before,
                    "draft_bill_already_in_erp_when_killed": draft_existed,
                    "final_status": items[inv].get("status"), "attempts": items[inv].get("attempts"),
                    "resumed_existing_bill": (items[inv].get("result") or {}).get("resumed"),
                    "seconds_from_kill_to_final": round(t1 - t0), "bills_for_this_invoice": len(bills),
                    "bill_states": [b["state"] for b in bills]})
        print("   trial", n + 1, out[-1], flush=True)
    return {"trials": out,
            "posted_exactly_once": sum(t["final_status"] == "posted" and t["bills_for_this_invoice"] == 1
                                       and t["bill_states"] == ["posted"] for t in out),
            "of": trials}


def model_down(odoo: OdooView) -> dict:
    """The model server on the laptop stops for 75 seconds while three invoices arrive."""
    reset()
    exe = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Ollama"
    t0 = time.time()
    subprocess.run(["taskkill", "/F", "/IM", "ollama app.exe"], capture_output=True)
    subprocess.run(["taskkill", "/F", "/IM", "ollama.exe"], capture_output=True)
    ids = {k: put(k) for k in ("P02", "P03", "P04")}
    time.sleep(75)
    code, body = health()
    during = {"agent_health": code, "model_error": body.get("checks", {}).get("model", {}).get("error"),
              "statuses": {k: item(v).get("status") for k, v in ids.items()},
              "bills_in_erp_during_outage": len(odoo.bills())}
    t1 = time.time()
    subprocess.Popen([str(exe / "ollama app.exe")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    items, _ = wait_final(ids, 600)
    t2 = time.time()
    time.sleep(35)
    ev = watchdog_events(t0)
    return {"outage_seconds": round(t1 - t0), "during_outage": during,
            "alarm_fired_after_seconds": first_event(ev, "ALERT", t0),
            "all_invoices_final_after_recovery_seconds": round(t2 - t1),
            "alarm_cleared_after_recovery_seconds": first_event(ev, "RECOVERED", t1), **tally(items, odoo)}


DRILLS = {"erp_down": erp_down, "db_paused": db_paused, "agent_killed": agent_killed, "model_down": model_down}


def main():
    names = sys.argv[1:] or list(DRILLS)
    out_path = ROOT / "results" / "project-2" / "drills.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    results = json.loads(out_path.read_text("utf-8")) if out_path.exists() else {}
    odoo = OdooView()
    try:
        for name in names:
            print(f"== {name}: {DRILLS[name].__doc__.strip()}", flush=True)
            results[name] = {"run_at": datetime.now().isoformat(timespec="seconds"), **DRILLS[name](odoo)}
            print(json.dumps(results[name], indent=1), flush=True)
            out_path.write_text(json.dumps(results, indent=1), "utf-8")
    finally:
        odoo.close()


if __name__ == "__main__":
    main()
