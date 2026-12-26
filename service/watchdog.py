"""The alarm. Runs as its own small process, apart from the service it watches.

Every INTERVAL seconds it asks the service "are you healthy?". It raises an alert when the
answer has been "no" (or there was no answer at all) FAIL_AFTER times in a row, and a recovery
notice when it is healthy again. Alerts are written as JSON log lines and, if ALERT_WEBHOOK_URL
is set, posted there too (a Slack or ntfy webhook, for example).

It is deliberately separate: an alarm that lives inside the thing it watches goes silent at
exactly the moment it is needed.
"""
import json
import os
import sys
import time

import requests

URL = os.environ.get("WATCH_URL", "http://127.0.0.1:8080/health")
INTERVAL = float(os.environ.get("WATCH_INTERVAL_SECONDS", "15"))
FAIL_AFTER = int(os.environ.get("WATCH_FAIL_AFTER", "2"))
WEBHOOK = os.environ.get("ALERT_WEBHOOK_URL", "")


def emit(event: str, **fields) -> None:
    line = {"time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z", "epoch": round(time.time(), 2),
            "logger": "watchdog", "event": event, **fields}
    print(json.dumps(line), flush=True)
    if WEBHOOK and event in ("ALERT", "RECOVERED"):
        try:
            requests.post(WEBHOOK, json={"text": f"invoice-agent {event}: {fields.get('detail', '')}"}, timeout=5)
        except requests.RequestException as e:
            print(json.dumps({"logger": "watchdog", "event": "webhook_failed", "error": type(e).__name__}), flush=True)


def probe() -> tuple[bool, str]:
    try:
        r = requests.get(URL, timeout=10)
        if r.status_code == 200:
            return True, ""
        try:
            bad = {k: v.get("error", "failed") for k, v in r.json().get("checks", {}).items() if not v.get("ok")}
        except ValueError:
            bad = {"http": r.status_code}
        return False, json.dumps(bad)[:400]
    except requests.RequestException as e:
        return False, f"no answer from the service: {type(e).__name__}"


def main() -> None:
    emit("started", url=URL, interval=INTERVAL, fail_after=FAIL_AFTER)
    failures, alerting = 0, False
    while True:
        ok, detail = probe()
        if ok:
            if alerting:
                emit("RECOVERED", detail="healthy again")
            failures, alerting = 0, False
        else:
            failures += 1
            emit("unhealthy", consecutive=failures, detail=detail)
            if failures >= FAIL_AFTER and not alerting:
                alerting = True
                emit("ALERT", detail=detail)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
