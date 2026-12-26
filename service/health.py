"""Is the service able to do its job right now?

"The process is running" is not the question. A page can load while every data call behind it
fails. So each check here exercises a real dependency, the way a real invoice would:

    erp     one authenticated API call that has to read from Odoo's database
    model   the model server answers and has the models this service is configured to use
    queue   nothing has been stuck unfinished for longer than it should be

/health returns 200 only if every check passes, 503 otherwise, with the detail in the body.
"""
import os
import time

import requests

from agent.erp import Odoo, OdooError
from agent.models import OLLAMA_URL

from .store import Store

STUCK_AFTER_SECONDS = float(os.environ.get("QUEUE_STUCK_AFTER_SECONDS", "600"))


def check_erp(erp: Odoo) -> dict:
    t0 = time.perf_counter()
    try:
        probe = Odoo(erp.url, erp.session.headers["X-Odoo-Database"],
                     erp.session.headers["Authorization"].split(" ", 1)[1], retries=1)
        ctx = probe.ping()
        return {"ok": True, "ms": round((time.perf_counter() - t0) * 1000), "uid": ctx.get("uid")}
    except OdooError as e:
        return {"ok": False, "ms": round((time.perf_counter() - t0) * 1000), "error": str(e)[:300]}


_bedrock_cache: dict = {"at": 0.0, "result": None}


def check_bedrock(model) -> dict:
    """One real one-token call, repeated at most every five minutes: it costs money to ask."""
    if _bedrock_cache["result"] and time.time() - _bedrock_cache["at"] < 300 and _bedrock_cache["result"]["ok"]:
        return {**_bedrock_cache["result"], "cached": True}
    t0 = time.perf_counter()
    try:
        model.ping()
        out = {"ok": True, "ms": round((time.perf_counter() - t0) * 1000)}
    except Exception as e:
        out = {"ok": False, "ms": round((time.perf_counter() - t0) * 1000), "error": str(e)[:300]}
    _bedrock_cache.update(at=time.time(), result=out)
    return out


def check_model(needed: list[str], model=None) -> dict:
    if os.environ.get("MODEL_PROVIDER", "ollama") == "bedrock":
        return check_bedrock(model)
    t0 = time.perf_counter()
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        r.raise_for_status()
        have = {m["name"] for m in r.json().get("models", [])}
        have |= {n.removesuffix(":latest") for n in have}
        missing = [m for m in needed if m not in have]
        out = {"ok": not missing, "ms": round((time.perf_counter() - t0) * 1000)}
        if missing:
            out["error"] = f"model(s) not loaded on the server: {missing}"
        return out
    except requests.RequestException as e:
        return {"ok": False, "ms": round((time.perf_counter() - t0) * 1000), "error": type(e).__name__}


def check_queue(store: Store) -> dict:
    counts, age = store.counts(), store.oldest_unfinished_age()
    out = {"ok": age < STUCK_AFTER_SECONDS and counts["failed"] == 0,
           "oldest_unfinished_seconds": round(age), **counts}
    if counts["failed"]:
        out["error"] = f"{counts['failed']} invoice(s) failed and need a person (GET /invoices?status=failed)"
    elif not out["ok"]:
        out["error"] = f"an invoice has been unfinished for {round(age)} s"
    return out


def health(erp: Odoo, store: Store, needed_models: list[str], model=None) -> tuple[bool, dict]:
    checks = {"erp": check_erp(erp), "model": check_model(needed_models, model), "queue": check_queue(store)}
    ok = all(c["ok"] for c in checks.values())
    return ok, {"ok": ok, "checks": checks}
