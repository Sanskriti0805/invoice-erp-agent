# Incident: the page loaded, the data did not

A post-incident review of a real outage on an earlier project of mine. It is the reason the
invoice agent's health check is built the way it is.

## Summary

A live demo link kept returning HTTP 200 and rendering its page while every database-backed
feature behind it was failing. From the outside nothing looked wrong; only the view that
needed data said "Could not load the data."

| | |
|---|---|
| Project | Verdict, an earlier project of mine with a static front end and a hosted Postgres |
| When | Between 20 and 30 Nov 2026. The exact day it paused is not known, which is itself part of the finding. |
| Visible sign | One view showing "Could not load the data." The URL itself still answered 200. |
| User impact | The data-backed view failed for anyone who opened the link in that window. The parts that ran in the browser kept working, which made the page look healthy. |
| Data loss | None. 20 entries, 6 follow-ups and 6 verdicts were intact after restore. |
| Time to restore, once noticed | A few minutes: one click, then waiting for the database to come up. |

## What happened

1. The backend was a Supabase project on the free tier. Free-tier projects pause themselves
   after about seven days without traffic.
2. Nobody used the demo for a week, so it paused. The database hostname stopped resolving at
   all (NXDOMAIN). Every read and write failed.
3. The front end was a static site on Vercel. It has no dependency on the database to *load*,
   so it kept answering 200 and showing its page.
4. The one view that needed data showed "Could not load the data." A rule engine that ran
   entirely in the browser kept working, so most of the page looked fine.
5. Restoring was one click in the Supabase dashboard. For a few minutes the project showed
   "Coming up..." and requests returned HTTP 521 until Postgres accepted connections.
6. All data came back, although the dashboard had shown "LAST BACKUP: No backups": a pause is
   not a delete.

## Why it was not noticed

- The only signal anyone would have watched, "does the URL answer", stayed green throughout.
- Nothing checked the data path.
- The failure was quiet: no failed deploy, and nothing in the app's own logs, because the app
  was not running any server-side code.

## Root cause

A health signal that measured the wrong thing. "The page loads" was treated as "the product
works". The two came apart the moment a dependency disappeared.

The pause itself is documented platform behaviour, not a bug. The gap was mine: a link
meant for other people depended on something that switches itself off.

## The practice since

- Before sending or re-sending a live link, check the backend, not the page: resolve the
  database hostname and make one authenticated call.

## What I built differently because of it

In this repository:

- **`/health` exercises the real path.** It makes one authenticated call that Odoo can only
  answer by reading its database, and it asks the model server for the models the agent needs.
  It returns 200 only if all of that works. ([`service/health.py`](../service/health.py))
- **"Is the process up" is a separate question**, `/live`, used only to restart a hung process.
  It is never used to decide whether the product works.
- **The alarm is a separate process** that polls `/health`, so it still speaks when the thing
  it watches cannot. ([`service/watchdog.py`](../service/watchdog.py))
- **The same failure is one of the drills.** `db_paused` in [`eval/drills.py`](../eval/drills.py)
  stops the database while Odoo's web process stays up. Odoo's own health page still answered
  `200 {"status": "pass"}`; the agent's health check was red and the alarm fired after 40
  seconds. No invoice was lost.

## What I would still do

- Alert on the absence of traffic for anything that pauses when idle.
- Put the date of the last successful data call on the page itself, so a stale demo says so.


---

Dates and details are from notes written on 29 Nov 2026, right after the restore.
