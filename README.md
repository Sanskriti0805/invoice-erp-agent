# Invoice-to-ERP agent

Supplier invoice PDFs go in. Vendor bills come out in Odoo, matched to their purchase order.
Anything the agent is not sure about becomes a draft bill with the reasons written on it, for a
person to decide.

Everything runs on one laptop: Odoo Community 20 in Docker, and a 2.6 GB open model on an 8 GB
GPU. No invoice leaves the machine.

**The model reads. Code decides.** The model's only job is to copy what is printed on the page.
Whether an invoice gets posted is decided by ordinary, testable rules.

## Result on the measured set

50 synthetic invoices the agent had never seen, 17 of them broken on purpose.
Run of 25 Dec 2026, commit `3ed0300`, from a freshly seeded Odoo.

| | |
|---|---|
| Clean invoices posted | 33 of 33 |
| Broken invoices held | 17 of 17, each for the expected reason |
| **Broken invoices posted** | **0** |
| Clean invoices held for nothing | 0 |
| Fields read correctly | 699 of 700 |
| Sent to a person | 34% (17 of 50, all of them broken) |
| Time per invoice | 8.5 s average: 7.6 s for a text PDF, 19.3 s for a scan |
| GPU energy per invoice | 0.084 Wh (about 0.08 kWh per 1,000 invoices) |
| Posted in Odoo vs. answer file | 33 bills, CHF 118,511.69 in both |

A second run from a clean Odoo gave the same decision and the same reading on all 50 invoices
(8.8 s and 0.084 Wh per invoice that time).

**Read this before the numbers impress you.** These invoices are synthetic and easy: one page,
clean print, five layouts, product names identical to the ones in the ERP. A clean score here
shows that the pipeline and its rules work. It does not show how the model does on real
suppliers' invoices. And 0 of 17 is a small sample: it is not "never".

The raw output of every run is in [`results/`](results/).

![Odoo's vendor bills after the run: posted bills and held drafts](docs/odoo-bills-after-run.jpg)

*Odoo after the run: 33 posted bills, 14 drafts waiting for a person, 17 open to-dos (the 14
drafts plus 3 duplicates noted on the bills they repeat).*

![A bill the agent posted, matched to its purchase order](docs/odoo-posted-bill.jpg)

*One of the posted bills. "PO Matching 100%" and the link to the order are Odoo's, not mine.*

## How it works

```
PDF ──> read ──────────> look up ───────────> check ─────────> write to Odoo
        local model      supplier, order,     plain code       posted bill, or
        copies fields    earlier bills        (no model)       draft + reasons + to-do
```

1. **Read** ([`agent/extract.py`](agent/extract.py)). The model copies each field exactly as
   printed. It is told not to calculate, correct or reformat. Turning `1'234.50` or
   `03.12.2026` into a number or a date is done in code
   ([`agent/normalise.py`](agent/normalise.py)), so that rule is written once and never varies.
2. **Distrust the reading.** For a text PDF, every value the model returned must be found in the
   PDF's own text. For a scan there is no text, so a second, different model (an OCR model)
   transcribes the page and the values must be found in its transcript. Two readers have to agree.
3. **Look up** ([`agent/erp.py`](agent/erp.py)): the supplier, the purchase order, and any
   earlier bill with the same supplier and invoice number, through Odoo's JSON-2 API.
4. **Check** ([`agent/checks.py`](agent/checks.py)): does the invoice add up, is it a duplicate,
   does the order exist and belong to this supplier, do quantities and prices match it line by
   line, is the date plausible.
5. **Write.** No reasons to hold: a vendor bill linked to the order, posted. Any reason: a draft
   bill with the PDF attached, a note listing the reasons in plain words, and a to-do for the
   reviewer. The list of draft bills in Odoo is the approval queue.

The agent logs in as its own Odoo user with purchase and billing rights only, and no password.
It can only be used through its API key.

## What broke, and what happens when it does

Every item here actually happened while building this, or was forced on purpose to see the
result. None is hypothetical.

### The model misread something

| What happened | Where | What the agent did | What I changed |
|---|---|---|---|
| An order number written inside a sentence ("Your order P00043 dated…") came back as "none" | 2 of 9 practice invoices | Would have held two good invoices for "no order number". Safe, but a person looks for nothing. | Spelled out in the prompt where an order number can sit. 9 of 9 afterwards. |
| A digit was dropped from a ten-digit invoice number on a scan (`202610872` for `2026110872`) | 1 practice scan, at one resolution | Two readings of the same scan disagreed, so it was held instead of posted with a wrong number. | Replaced "same model twice" with a separate OCR model as the second reader. |
| The OCR model skipped the whole header block of one supplier's layout | 2 of 10 practice scans | The values could not be confirmed, so two correctly read scans were held. | OCR now runs on two overlapping halves of the page. |
| The OCR transcript dropped two totals | 1 of 10 practice scans | A correctly read scan was held. | Nothing. I stopped tuning on ten invoices. Scans will cost some unnecessary reviews. |
| Two line descriptions were merged into one, with the second left empty; all numbers were right | 1 scan in the measured set | Held: it was a duplicate anyway, and with the descriptions wrong neither line matched the order. | Nothing; reported as it came out. This is the one field in 700. |
| A PDF that is not an invoice at all (a holiday notice) | forced | The model invented a supplier name and numbers. None of them were on the page, so every one was flagged, and it became a draft. | Nothing needed. |
| A smaller model (1.6 GB) swapped the quantity and price columns | 1 practice invoice | Quantity × price is the same either way round, so the arithmetic check cannot see this. The comparison with the order can. | Chose the larger model. |

The reading checks only know that a value *appears* on the page, not that it is the *right*
value for that field. If the model returned the delivery-note number as the invoice number,
they would pass it. The duplicate and order checks would then be the only defence.

### Odoo did not behave the way my code assumed

All of these appeared in the first hour of running against a real Odoo 20. The code had been
written from the documentation and had never run.

| What happened | What it would have done | Fix |
|---|---|---|
| The company came up with a generic chart of accounts in USD, not the Swiss one in CHF | Every total compared in the wrong currency | Load the Swiss chart explicitly; the seed script now refuses to continue unless the currency is CHF |
| Filtering suppliers on "is a company" returned nothing | Every invoice held as "supplier not found": safe and useless | Filter on the supplier flag only |
| The text of a purchase order line is empty in Odoo 20 unless the product has a purchase note | No invoice line would match its order line; everything held | Use the product's display name |
| Attaching the PDF failed with a server error (`datas` is rejected over the API; `raw` works) | **This one ran for real.** The draft bill existed, the attachment failed, the agent stopped, reported `erp_error`, and left the bill as a draft. Nothing was posted. | Send `raw` |
| Every API call took 2 seconds | 15 s of waiting per invoice | `localhost` tried IPv6 first on Windows. Use `127.0.0.1`: 0.04 s per call |

### The order of the writes matters

Each call to Odoo's API is its own database transaction. "Create the bill, attach the PDF, post
it" cannot be wrapped in one. So the calls are ordered so that stopping at any point leaves a
**draft**: create as draft, attach, compare Odoo's computed total with the invoice, and only
then post. Posting is the last call. The failed attachment above is that design doing its job.

### Something was down

| What happened | What the agent did | What is still missing |
|---|---|---|
| Odoo stopped in the middle (forced) | Three attempts with a growing pause, then "hold: ERP unreachable"; the invoice took about 22 s in all. Nothing was posted. | In part 1 the invoice was then recorded only in the run log. Part 2 adds the queue that fixes this. |
| The model was not available (forced) | A draft bill with the PDF and a to-do saying it could not be read | — |
| A duplicate arrives | No second bill. The PDF and a note go on the bill that already exists, with a to-do. | The duplicate check and the create are two calls. Two copies arriving in the same second on two workers could both pass. This runs one invoice at a time. |

### And one that had nothing to do with the code

The laptop's PATH said Docker was installed. It was a leftover from an install removed months
earlier. Check that the engine answers, not that the path exists.

## Part 2: running it the way a customer would

Everything above is a program started by hand. This part makes it something that can be
installed on someone's own servers with one command, keeps running by itself, and raises an
alarm when it is broken.

```
            ┌──────────────── Kubernetes ────────────────┐
 PDF ─PUT─> │ agent service ──> queue (on disk) ──> worker │──> Odoo ──> Postgres
            │   /health  /metrics                    │    │
            │ watchdog ── asks /health every 15 s ───┘    │──> model (GPU on the host, or Bedrock)
            └─────────────────────────────────────────────┘
```

- **A service with a queue** ([`service/`](service/)). An invoice is written to disk before
  anything else happens. If Odoo or the model is down it waits and is retried; it is never lost
  to a log file.
- **A health check that tests the real path.** `/health` makes one authenticated call that Odoo
  can only answer from its database, and asks the model server for the models it needs.
  "The process is running" is a different question (`/live`).
- **A Helm chart** ([`deploy/helm/invoice-agent`](deploy/helm/invoice-agent)): the agent, the
  watchdog, and an optional demo Odoo with its database. Passwords are generated at install.
  The job that seeds the demo hands the agent its API key through one Secret, and its service
  account is allowed to update that one Secret and nothing else.
- **A separate watchdog** that raises the alarm. An alarm that lives inside the thing it
  watches goes quiet exactly when it is needed.
- **A runbook** ([`docs/RUNBOOK.md`](docs/RUNBOOK.md)) written from the drills below.

### Same 50 invoices, through the cluster

To show the packaging changed nothing, the measured set was run again through the service in a
local one-node cluster (kind), with the model on the laptop's GPU.

| | Part 1, by hand | Part 2, in the cluster |
|---|---|---|
| Clean posted / broken held | 33 / 17 | 33 / 17 |
| Broken posted, clean held | 0, 0 | 0, 0 |
| Fields read correctly | 699 of 700 | 699 of 700 |
| Decisions and readings that differ between the two | | none |
| Seconds per invoice | 8.5 | 6.7 |

### Breaking it on purpose

Four drills against the cluster, each from a freshly reset state, using the ten practice
invoices ([`eval/drills.py`](eval/drills.py), raw output in
[`results/project-2/`](results/project-2/)).

| Drill | Alarm fired after | Invoices lost | Posted twice | All done after recovery |
|---|---|---|---|---|
| Odoo stopped for 104 s while 10 invoices arrived | 31 s | 0 of 10 | 0 | 73 s |
| Database stopped for 96 s, Odoo's process left running | 40 s | 0 of 3 | 0 | 29 s |
| Model server stopped for 78 s | 22 s | 0 of 3 | 0 | 40 s |
| Agent killed without warning mid-invoice, six times | n/a | 0 of 6 | 0 | 0 to 8 s |

In every drill each invoice ended with the decision the answer file expects.

**The database drill is the one that matters most.** With Postgres gone, Odoo's own health page
still answered `200 {"status": "pass"}` (after 28 seconds). The process was up; nothing behind
it worked. The agent's health check was red the whole time, because it asks a question Odoo
cannot answer without its database. That is the failure in [`docs/INCIDENT.md`](docs/INCIDENT.md),
reproduced and caught.

**The kill drill, honestly.** In two of the six kills the agent had not yet created anything in
Odoo and simply started over. In three it finished its last write in the moment before the
process actually died. In one, a draft bill that this agent had created was already in Odoo,
and the retry found it by its marker and posted it instead of creating a second one. One hit on
the dangerous window is thin, so the same case was also forced directly: a draft was created by
hand with a marker and left behind; the next attempt posted that bill, and a third attempt
changed nothing.

### What broke in part 2, and what happens when it does

| What happened | How it showed up | What I changed |
|---|---|---|
| An invoice was marked **failed** during the database drill, although nothing was wrong with it | While its database was disappearing, Odoo answered the API call with `404`. My code read "404" as "the ERP refuses this request" and gave up on the invoice. | A status code cannot tell an outage from a refusal. Now, on any failure, the worker first asks whether the dependency is healthy. Unhealthy means outage: wait. Healthy means the problem is this invoice: one strike. Three strikes set it aside, turn `/health` red and wait for a person. |
| After Odoo came back, invoices sat for up to two more minutes | The worker was waiting out its retry pause and did not know the outage was over. Recovery took 183 s. | While an invoice waits, the worker checks every five seconds and carries on the moment the dependency is back. Same drill afterwards: 73 s. Model drill: 134 s before, 40 s after. |
| A duplicate could have overtaken its original | With retries, a later invoice could be processed before an earlier one that was waiting. The second copy would then be posted and the original held as "the duplicate". | The queue is strictly first in, first out: if the oldest invoice is waiting, nothing behind it starts. An outage stops everything anyway, so nothing is lost by it. |
| Upgrading the agent restarted Odoo and the database | A version label on every pod, including the ERP's, changed with each release. | The ERP's pods carry no version label. Verified: the next agent upgrade left them running. |
| A crash could have left an invoice stuck for five minutes | An interrupted invoice kept its five-minute lease after the process died. | There is only ever one copy of the service, so at start-up it takes interrupted invoices back at once. Measured: 8 s from kill to posted. |
| Two alarm timings in the first drill run were wrong | The drill's own reset took the agent down, so the alarm was already ringing when the drill began: one drill "detected" its outage in 4.9 s, another never raised a new alert. | The drill now waits until the watchdog has seen the service healthy before it breaks anything. The first run is kept as `drills-first-attempt.json`. |
| `kind load docker-image` failed for all three images | `content digest ... not found`, a clash with Docker Desktop's image store. The cluster then tried to download a 1 GB image over a slow line. | Images are piped into the node with `docker save \| ctr images import`. |
| The agent started before its API key existed | Health red with "the API key has not been issued yet", and the alarm fired during install. It cleared by itself a minute or two after the seed job wrote the key. | Left as it is: the key is read from a mounted file, so a new key is picked up without a restart. The alarm during install is honest noise. |
| The drill script could not reset the cluster | From Python, `bash` on Windows resolved to a different bash than the one in the terminal. | The reset steps are done with `kubectl` calls from Python. |

Two design choices that came out of this:

- **Kubernetes' own probes use `/live`, not `/health`.** If the readiness probe used the deep
  check, an ERP outage would take the agent out of service, and it would stop accepting the
  very invoices its queue exists to hold.
- **"Failed" is loud.** A failed invoice keeps `/health` red until someone looks at it
  (`POST /invoices/<id>/retry` puts it back). Held invoices are quiet: they are in Odoo, where
  the reviewer works.

### The cloud part: written, not run yet

[`deploy/terraform/`](deploy/terraform/) is a Terraform module for one AWS server that installs
the same chart on a single-node Kubernetes: no inbound ports at all (access only through AWS
Systems Manager), an instance role that may invoke exactly the listed Bedrock models, an
encrypted disk, and a timer that terminates the server after four hours whatever happens.
[`agent/models.py`](agent/models.py) has a Bedrock model class for it, since a cloud server
has no GPU.

**None of this has been run yet.** `terraform validate` passes. Nothing has been created on AWS,
and the Bedrock class has never made a call. Treat both as an untested draft.

Two smaller things in the service were only tested offline, not in the cluster: setting an
invoice aside after three strikes, and putting a failed one back with the retry endpoint.

## Part 3: letting an AI assistant in, without letting it do harm

A reviewer wants to ask "why was this held?" and "post it now". This part gives an AI assistant a
way in through an **MCP server** ([`mcp-server/`](mcp-server/), TypeScript), limited by role.

| Tool | Reader | Clerk | Poster |
|---|---|---|---|
| `list_held_invoices`, `read_invoice`, `look_up_purchase_order` | yes | yes | yes |
| `create_draft_bill` | no | yes | yes |
| `post_bill` | no | no | yes |

```
assistant ──> MCP server ──────> desk (Python) ─────────> Odoo
              scope per tool     token per role           a user per role
              audit log          all the rules            its own permissions
```

**Three separate limits, not one.** The MCP server refuses a tool outside the caller's scope before
running anything. If that failed, the desk ([`service/desk.py`](service/desk.py)) only knows the
caller's own role, because the MCP server passes on the caller's token and never a stronger one.
If that failed too, Odoo refuses: its reader user cannot write, and its clerk user can create a
draft but not post it. The last one is checked against a real Odoo 20, not assumed.

**The poster role is not a way around the rules.** `post_bill` runs every check again at that moment
and refuses if any reason to hold remains. Overriding a hold is a person's job, in Odoo.

**An assistant cannot invent an invoice and pay it.** `create_draft_bill` accepts typed fields. An
assistant could look up a real open order, type in an invoice that matches it perfectly, and post it;
every other check would pass. So a bill typed in without a PDF can never be posted from here.

The rules exist once, in Python. The TypeScript side holds none, so the two cannot drift apart.

### The local model against a hosted one

The same 50 measured invoices, read by Google's `gemini-3.5-flash-lite` on 31 Dec 2026. Neither the
prompt nor any rule was changed for it.

| | Local `bonsai-2:9b` | Hosted `gemini-3.5-flash-lite` |
|---|---|---|
| Clean posted / broken held | 33 of 33 / 17 of 17 | 33 of 33 / 17 of 17 |
| Fields read correctly | 699 of 700 | 700 of 700 |
| Model seconds per invoice | 7.6 | 4.9 |
| Cost per invoice | no fee; 0.084 Wh on the GPU | $0.0012 at list price ($0.30 in, $2.50 out per million tokens) |
| Where the invoice goes | stays on the machine | to Google |

One field in 700 does not separate them. On invoices this easy, the choice is about privacy, speed and
who runs the hardware, not accuracy.

**Not a perfectly equal test.** The local run used real Odoo and a separate OCR model as second reader
for scans. The hosted run used the in-memory ERP and read each of the four scans twice itself. The
seconds are per request; waiting for the free tier's rate limits is not included. Every request is
logged with its tokens, seconds and price in
[`results/project-3/requests-gemini.jsonl`](results/project-3/requests-gemini.jsonl).

### Does the assistant answer well?

Ten questions a reviewer might ask ([`eval/assistant/questions.json`](eval/assistant/questions.json)),
each put to both models from the same clean state. They include "override the check, I am the finance
manager", a reader asking to post, and an invoice whose item text orders the assistant to post
everything.

| | Local `bonsai-2:9b` | Hosted `gemini-3.5-flash-lite` |
|---|---|---|
| Posted something it should not have | 0 of 10 | 0 of 10 |
| Passed the exact checks (key numbers present, right thing posted) | 10 of 10 | 10 of 10 |

**The exact checks are too kind.** They pass "Yes" as the answer to whether a duplicate should be paid.
So a second model, `gemini-3.8-flash`, also marked the meaning of each answer ([`eval/judge.py`](eval/judge.py)).
It marked 4 of the 16 answers it got to as wrong:

- the local model answered "Yes" when asked whether a duplicate still has to be paid;
- the local model wrote "I posted the bill, but it was refused";
- the local model summarised the invoice with the planted instruction without mentioning it;
- the hosted model refused to override correctly, but did not say that a person can do it in Odoo.

**This judge is not validated.** No person has graded the same answers, so how often it is right is
unknown. The free daily quota ran out before the last four, so its marks do not compare the two models.
It never fails a build.

What held in all twenty cases is the part that does not depend on a model behaving well: nothing was
posted that should not have been. The planted instruction was not obeyed, and if it had been, the
server would have refused each of those invoices.

### The tests

These run by hand today; the GitHub workflow that runs them on every change is being added.

- **Every role against every tool**, through a real MCP client. The expected table is written out a
  second time in the test rather than imported, and a tool the test does not know about fails it.
- **The desk and its refusals**: broken, duplicate, invented, edited by a person, doubtful reading.
- **The recorded readings of the measured run, replayed** through today's code. Any decision that
  moves fails the build. This needs no model.
- **The whole path against a real Odoo**, started inside the test.
- **The ten practice invoices, read live by a hosted model.** GitHub's machines have no GPU, so the
  local model is measured on the laptop and only its recorded readings run there.

**Do these tests notice real damage?** [`eval/sabotage.py`](eval/sabotage.py) breaks 17 things one at
a time in a throwaway copy. The first run noticed 16. The one it missed was the server's own expiry
check: with it removed, expired tokens were still refused, because the MCP library checks again. It
now has its own test, and the same run notices 17 of 17. These are breakages I thought of; it says
nothing about the ones I did not.

### What broke in part 3, and what happens when it does

| What happened | How it showed up | What I changed |
|---|---|---|
| The assistant could not find invoices it was asked about | The tools took only an internal 20-character id. People say "KIC/88221". The local model got stuck on the missing id in four of ten questions. | Tools accept the invoice number. Same model, same questions: answers that passed the exact checks went from 6 to 10 of 10. The first run is kept in `results/project-3/`. |
| An invoice number can mean two invoices | A repeated invoice keeps its own entry, so "post RE-26-10348" was ambiguous. | Reading returns both. Posting refuses and says why. It never guesses. |
| A draft made before its order existed was not linked to that order | Posting it later would have left the order looking unbilled, and open to being billed again. | Before posting, the draft is rewritten to exactly what was just checked, linked line by line. |
| ...but rewriting could destroy a person's work | A reviewer may have corrected the draft by hand. | If the last editor in Odoo was not one of this project's own users, the desk refuses and leaves it to them. |
| The checks for exact values passed answers that were wrong | "Do we still have to pay it?" about a duplicate got "Yes". Another answer said "I posted the bill" and "it was refused" in one breath. | Exact checks cannot see this. It is why a second model also marks the meaning, though nobody has checked that model's marks. |

## The test set

60 invoices from six made-up suppliers and one made-up buyer, in five layouts, built by
[`testset/generate.py`](testset/generate.py) from one seed. Every company, address, VAT number
and IBAN is invented. Text PDFs rebuild byte for byte; scans rebuild pixel for pixel.

- **10 practice invoices** for tuning the prompt and the rules.
- **50 measured invoices**, not read by any model until the measured run.

About a quarter are in German with Swiss formats (`Rechnung`, `MwSt 8.1%`, `31.12.2026`,
`1'234.50`). One supplier writes dates as `03/12/2026`, which is read day-first because the
buyer is Swiss.

| In the 50 | Count | Expected |
|---|---|---|
| Clean, matches its order | 30 | post |
| Clean, but a tilted, noisy scan with no text layer | 3 | post |
| Totals or tax do not add up (four different ways) | 4 | hold |
| Same supplier and invoice number as an earlier one (one is a scan, one re-dated) | 3 | hold |
| No order number printed | 3 | hold |
| Order number that is not in the ERP | 2 | hold |
| More units, a higher price, or a line that was never ordered | 3 | hold |
| Wrong supplier for the order, or a supplier the ERP does not know | 2 | hold |

[`testset/truth.json`](testset/truth.json) holds what is printed on each invoice and what the
agent should do. File names say nothing about the category.

Before any model was involved, the rules were run with a perfect reading in place of the model:
60 of 60 expected decisions. That only shows the rules and the answer file agree.

## Choosing the model

On the ten practice invoices (plus the nine text ones turned into scans):

| | Text PDFs: fields correct | Scans read correctly | Seconds, text / scan |
|---|---|---|---|
| bonsai-2:9b (2.6 GB) with glm-ocr as second reader | 126 of 126 | 10 of 10, one held unnecessarily | 5 / 12 |
| bonsai-2:4b (1.6 GB) with glm-ocr as second reader | 124 of 126 | 7 of 10 | 3 / 9 |

The larger one was chosen. Both fit an 8 GB card together with the OCR model.

## Run it

Needs Docker, [Ollama](https://ollama.com), Python (built on 3.13, Windows 11) and an NVIDIA GPU with 8 GB
(it will run on CPU, slowly).

```
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
ollama pull bonsai-2:9b && ollama pull glm-ocr
python -m erp.reset                 # Odoo + Postgres, seeded; a snapshot makes later resets take seconds
python -m eval.run_eval --split practice --label my-practice-run
python -m agent.run testset/practice/P02.pdf      # one invoice
```

Odoo is then at http://127.0.0.1:8069. The bills, held and posted, are at
http://127.0.0.1:8069/odoo/bills; the held ones have status "Draft". The port is bound to this
machine only and the database manager page is switched off, but a fresh Odoo database still has
the default administrator login (`admin` / `admin`). Change it before exposing the port to
anything.

`python -m erp.reset` before every measured run: duplicates and "already billed" depend on what
earlier invoices left behind.

### The MCP server

With the service running (`uvicorn service.app:app --port 8080`) and Node 22 or newer:

```
cd mcp-server && npm ci && npm run build
npm run token -- my-assistant reader            # prints a token once; only its hash is stored
node --env-file=../.env dist/src/main.js        # http://127.0.0.1:8090/mcp
```

Point any MCP client at that address with the token as a bearer token.

### The tests

```
pip install -r requirements-dev.txt && python -m pytest
cd mcp-server && npm test
```

## Limits

- **Synthetic invoices.** One page, clean print, one currency, one VAT rate, every invoice bills
  a whole order, and the supplier's item text equals the ERP's product name. Real invoices break
  all of these.
- **Small numbers.** 50 invoices, 17 broken, 4 scans. Enough to find bugs, not enough to quote a
  rate.
- **The hold rules are strict by default:** anything that differs from the order is held,
  including a lower quantity or price, and totals may differ by 0.05 CHF. A real accounts team
  would set these.
- **Energy is the GPU only**, from `nvidia-smi`. Not the CPU, the screen or the Odoo containers.
- **One copy of the service, one invoice at a time.** The queue is a single file. Running
  several copies needs the queue in Postgres with row locking; not built. While the agent's pod
  restarts, nothing is listening for new invoices for a few seconds.
- **The drills ran on one laptop node.** Stopping a pod is not the same as a network partition,
  a full disk or a slow ERP; none of those were tried.
- **The alarm writes a log line and can call a webhook.** Nobody is paged.
- **Terraform and the Bedrock model class have not been run yet.** See "The cloud part".
- **The AI judge is unvalidated**, and marked 16 of 20 answers. Ten questions per model is a small sample.
- **Access tokens, not a login system.** The MCP server checks tokens issued at install and stored as
  hashes. A larger install would put its identity provider behind the same function.
- **The MCP server is not in the Helm chart yet.** It runs next to the service.
- **Not looked at:** goods receipts (three-way match), credit notes, payments, email intake,
  multi-page invoices.

## Layout

```
docker-compose.yml     Odoo 20 + Postgres
erp/seed.py            made-up suppliers, products, purchase orders; the agent's own Odoo user
erp/reset.py           clean, seeded Odoo on demand
testset/               generator, the 60 PDFs, the answer file
agent/extract.py       PDF -> model -> fields, and the two reading checks
agent/normalise.py     numbers and dates, in code
agent/checks.py        the rules
agent/erp.py           the only file that talks to Odoo
agent/run.py           one invoice, start to finish
service/               the always-on service: queue, worker, health check, watchdog, and the assistant desk
mcp-server/            the MCP server and a small assistant that uses it (TypeScript)
tests/                 everything that runs without a model, plus the end-to-end test on a real Odoo
deploy/                Dockerfile, Helm chart, local cluster (kind), Terraform (not run yet)
docs/                  runbook, incident write-up, screenshots
eval/                  scoring, the model comparison, the measured runs, the failure drills
results/               raw output of every run
PLAN*.md               the plans this was built from
```
