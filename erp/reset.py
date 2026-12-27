"""Give me a clean, seeded Odoo.

    python -m erp.reset            first time: build the database, seed it, keep a snapshot
    python -m erp.reset            later: restore the snapshot (a few seconds)
    python -m erp.reset --rebuild  throw the snapshot away and build again

Every measured run starts from this state, so results do not depend on what an earlier run
left behind.
"""
import argparse
import secrets
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DB, SNAPSHOT = "invoice_agent", "invoice_agent_seeded"
MODULES = "purchase,account,l10n_ch"


def compose(*args: str, stdin: str | None = None, check: bool = True) -> str:
    r = subprocess.run(["docker", "compose", *args], cwd=ROOT, input=stdin, text=True,
                       capture_output=True, encoding="utf-8")
    if check and r.returncode != 0:
        sys.exit(f"docker compose {' '.join(args)} failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r.stdout


def psql(sql: str, check: bool = True) -> str:
    return compose("exec", "-T", "db", "psql", "-U", "odoo", "-d", "postgres", "-Atc", sql, check=check)


def db_exists(name: str) -> bool:
    return psql(f"select 1 from pg_database where datname='{name}'").strip() == "1"


def drop(name: str) -> None:
    psql(f"select pg_terminate_backend(pid) from pg_stat_activity where datname='{name}'")
    psql(f'drop database if exists "{name}"')


def set_env(key: str, value: str) -> None:
    path = ROOT / ".env"
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    lines = [ln for ln in lines if not ln.startswith(f"{key}=")] + [f"{key}={value}"]
    path.write_text("\n".join(lines) + "\n", "utf-8")


def wait_for_odoo(timeout: int = 180) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if requests.get("http://127.0.0.1:8069/web/version", timeout=3).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    sys.exit("Odoo did not come up")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()
    if not (ROOT / ".env").exists():
        (ROOT / ".env").write_text((ROOT / ".env.example").read_text("utf-8"), "utf-8")

    compose("up", "-d", "db")
    compose("stop", "odoo", check=False)
    time.sleep(2)

    if args.rebuild or not db_exists(SNAPSHOT):
        print("building the database (a few minutes)...", flush=True)
        drop(DB)
        drop(SNAPSHOT)
        compose("run", "--rm", "odoo", "odoo", "-d", DB, "-i", MODULES, "--stop-after-init", "--no-http")
        out = compose("run", "--rm", "-T", "odoo", "odoo", "shell", "-d", DB, "--no-http",
                      stdin=(ROOT / "erp" / "seed.py").read_text("utf-8"))
        keys = [ln.split("=", 1)[1].strip() for ln in out.splitlines() if ln.startswith("APIKEY=")]
        if not keys:
            sys.exit(f"seeding failed:\n{out[-3000:]}")
        set_env("ODOO_API_KEY", keys[-1])
        for tag, name in [("READERKEY=", "ODOO_READER_KEY"), ("CLERKKEY=", "ODOO_CLERK_KEY")]:
            set_env(name, next(ln.split("=", 1)[1].strip() for ln in out.splitlines() if ln.startswith(tag)))
        for role in ("READER", "CLERK", "POSTER"):          # what the MCP server uses to reach the desk
            set_env(f"DESK_TOKEN_{role}", secrets.token_urlsafe(32))
        psql(f'create database "{SNAPSHOT}" template "{DB}"')
        print("seeded and snapshotted")
    else:
        drop(DB)
        psql(f'create database "{DB}" template "{SNAPSHOT}"')
        print("restored from snapshot")

    compose("up", "-d", "odoo")
    wait_for_odoo()
    print("Odoo is up at http://127.0.0.1:8069  (database: invoice_agent)")


if __name__ == "__main__":
    main()
