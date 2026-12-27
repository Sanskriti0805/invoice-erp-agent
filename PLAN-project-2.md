# Project 2 plan: install it the way a customer would run it

Written 26 Dec 2026, approved the same day.

**Outcome, 27 Dec 2026:** everything on the laptop was built and measured as planned. The AWS
part is written and validated but postponed: nothing has been created on AWS.

**Your choices:** run the cloud part for real on AWS and delete it afterwards · approve this
plan once, then I build to the end and only stop for things that need you.

## In plain words

Project 1 is a program I start by hand on your laptop. A customer cannot use that. Project 2
turns it into something that can be installed with one command on a customer's own servers,
keeps running by itself, and raises an alarm when it is broken.

It answers three interview questions:
1. "Have you used Kubernetes and Terraform?"
2. "How do you know your deployment is healthy?"
3. "What happens to the work in progress when something goes down?"

## What gets built

1. **The agent becomes a small always-on service.** Invoices are dropped into it and wait in a
   queue. If Odoo is down, they wait and are retried; today they would be lost to a log file.
2. **A health check that tests the real path.** Not "the program is running" but "I can reach
   Odoo, log in, and reach the model". This is the lesson from your NyayMitra outage, where
   pages loaded while every data call failed.
3. **A Helm chart**: one installable package holding the agent, Odoo and its database, with
   passwords generated at install time instead of the default `admin` login project 1 still has.
4. **A local Kubernetes cluster on your laptop** (kind) running that package, with the model
   still on your GPU.
5. **An alarm.** A small watchdog checks health every minute and raises an alert when it fails.
6. **A Terraform script** that creates one server on AWS, installs the same package on it, and
   can delete everything again with one command.
7. **A runbook** (what to do when each alarm fires) and **`INCIDENT.md`** for your real
   NyayMitra outage. I draft it from what is already in your notes; you correct the facts.

## What gets measured

Failure drills, run on purpose, with real numbers in the README:

| Drill | What I measure |
|---|---|
| Stop Odoo while invoices are arriving | Seconds until the alarm fires; invoices lost (aim: 0); invoices posted twice after recovery (aim: 0) |
| Pause the database but leave Odoo "up" (your NyayMitra failure) | Does the health check go red although the program is running |
| Kill the agent halfway through an invoice | Is that invoice posted exactly once after restart |
| Stop the model | Are invoices held in the queue instead of failing |

Plus the same 50-invoice measured run as project 1, this time through the cluster, to show
packaging changed nothing: expected 33 posted and 17 held, reported as it comes out.

On AWS: the time from one command to a working install, a small run of invoices, and proof
that everything is deleted afterwards.

## The AWS part, and what it costs

- **One server for about three hours**, in Zurich if every piece exists there, otherwise
  Frankfurt. A t3.xlarge in Zurich is listed at $0.2112 an hour, a public address at $0.005 an
  hour, plus a few cents of disk.
- **Expected total: under $1. Hard cap: $5.** If anything looks like passing that, I stop and
  delete. I will show you the exact list of what Terraform is about to create before it
  creates anything, and the empty list after it is deleted.
- **The model there:** a cloud server has no GPU like your laptop. The cloud copy will read
  invoices with a Claude model through Bedrock inside your own AWS account, if your account
  has access. If it does not, I run a handful of invoices on the server's CPU and say so.
- **I need from you:** sign in to AWS in the terminal when I ask, and confirm it is your own
  personal account and not your employer's.

## On your laptop

- Start Docker Desktop (it is closed right now).
- I install three small tools with your yes to this plan: kind, Helm and Terraform. No admin
  click expected. Your connection is slow, so I avoid large downloads; the biggest is one
  Kubernetes image of a few hundred MB.

## Where it goes in the repository

```
service/            the always-on service, the queue, the health check
deploy/Dockerfile
deploy/helm/        the installable package
deploy/kind/        the local cluster
deploy/terraform/   the AWS script
docs/RUNBOOK.md
docs/INCIDENT.md
results/project-2/  raw output of every drill
```

Project 1's code is reused, not rewritten. The README gets a second "What broke, and what
happens when it does" section with the failures actually hit.

## Order of work

1. Service, queue and health check, tested on plain Docker first.
2. Helm chart on the local cluster; the 50-invoice run through it.
3. Alarm, then the four failure drills.
4. Terraform on AWS: create, test, delete.
5. Runbook, incident write-up, README.

I stop only for: starting Docker, the AWS sign-in, the Terraform "about to create this" list,
the incident facts, and before anything is pushed to the public repository.

## Honest limits, known now

- One server running a small Kubernetes is not a production cluster. The README will say so.
- The alarm is a simple watchdog, not a full monitoring stack; a full one is a multi-GB
  download on this connection.
- Terraform's state file holds the generated passwords. It stays on your laptop and out of git.
- If Bedrock access is not available, the cloud run reads only a few invoices.
