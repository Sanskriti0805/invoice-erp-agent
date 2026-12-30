"""Do the tests notice real damage? Break one thing at a time in a throwaway copy, run the tests that
need no model, and see whether they fail.   python -m eval.sabotage

Your working copy is never touched. A sabotage that the tests do not notice is reported, not hidden.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY, TS = "python", "typescript"
CASES = [  # (what was broken, file, before, after, which suite should notice)
    ("arithmetic is never checked", "agent/checks.py", "    for detail in arithmetic(inv, policy.amount_tolerance):", "    for detail in []:", PY),
    ("totals may be off by 500", "agent/checks.py", 'amount_tolerance: D = D("0.05")', 'amount_tolerance: D = D("500")', PY),
    ("billing more units than ordered is fine", "agent/checks.py", "if ln.quantity > pl.quantity:", "if ln.quantity > pl.quantity * 2:", PY),
    ("a price 6% too high is fine", "agent/checks.py", 'price_over_tolerance_pct: D = D("0")', 'price_over_tolerance_pct: D = D("10")', PY),
    ("another supplier's order is accepted", "agent/checks.py", "facts.supplier.id != po.supplier_id", "False", PY),
    ("dates are read month first", "agent/normalise.py", "return date(int(m[3]), int(m[2]), int(m[1]))", "return date(int(m[3]), int(m[1]), int(m[2]))", PY),
    ("values need not be on the page", "agent/extract.py", "if value is not None and _squash(str(value)) not in hay:", "if False:", PY),
    ("the desk posts without re-checking", "service/desk.py", "    if reasons:\n        raise Refused(reasons)\n    erp.rewrite_draft", "    erp.rewrite_draft", PY),
    ("typed-in invoices count as documents", "service/desk.py", "reading_problems=[NO_DOCUMENT]", "reading_problems=[]", PY),
    ("clerks may post, at the desk", "service/desk.py", 'at_least("poster")', 'at_least("clerk")', PY),
    ("a person's edits are overwritten", "service/desk.py", 'if erp.last_editor(own["id"]) not in bot_uids:', "if False:", PY),
    ("a later invoice may overtake a waiting one", "service/store.py", "\"select * from invoices where status in ('queued','waiting','processing') \"\n                \"order by received_at, rowid limit 1\").fetchone()\n            if row is None:", "\"select * from invoices where status in ('queued','processing') \"\n                \"order by received_at, rowid limit 1\").fetchone()\n            if row is None:", PY),
    ("clerks get the posting scope", "mcp-server/src/roles.ts", "clerk: [SCOPES.read, SCOPES.draft]", "clerk: [SCOPES.read, SCOPES.draft, SCOPES.post]", TS),
    ("post_bill asks for the wrong scope", "mcp-server/src/server.ts", "needs('post_bill', SCOPES.post)", "needs('post_bill', SCOPES.read)", TS),
    ("expired tokens still work", "mcp-server/src/tokens.ts", "row.expiresAt <= Date.now() / 1000", "false", TS),
    ("every call uses the strongest desk token", "mcp-server/src/desk.ts", "this.tokens[caller.role]", "this.tokens['poster']", TS),
    ("a refusal looks like a success", "mcp-server/src/server.ts", "isError: true,\n                        content: [{ type: 'text', text: `REFUSED", "isError: false,\n                        content: [{ type: 'text', text: `REFUSED", TS),
]


def run(case) -> dict:
    what, file, before, after, suite = case
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".venv", ".git", "node_modules", "dist", "service-data", ".env", "deploy", ".pytest_cache"))
        target = copy / file
        text = target.read_text("utf-8")
        if text.count(before) != 1:
            return {"broken": what, "suite": suite, "noticed": None, "error": f"found {text.count(before)} times in {file}"}
        target.write_text(text.replace(before, after), "utf-8", newline="\n")
        if suite == PY:
            cmd, cwd = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"], copy
        else:
            # Node looks for packages in parent folders, so the copy runs with the real node_modules linked in.
            link, real = copy / "mcp-server" / "node_modules", ROOT / "mcp-server" / "node_modules"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], check=True, capture_output=True)
            else:
                link.symlink_to(real)
            cmd, cwd = ["node", "--import", "tsx", "--test", "test/access.test.ts"], copy / "mcp-server"
        try:
            r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        finally:
            if suite == TS:                             # remove the link itself, never what it points at
                os.rmdir(link) if os.name == "nt" else link.unlink()
        lines = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith(("FAILED", "✖", "ERROR"))]
        return {"broken": what, "suite": suite, "noticed": r.returncode != 0, "first_failure": lines[0][:160] if lines else None}


def main():
    sane = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True, text=True)
    if sane.returncode:
        sys.exit("the tests already fail without any sabotage:\n" + sane.stdout[-1500:])
    with ThreadPoolExecutor(int(os.environ.get("SABOTAGE_WORKERS", "4"))) as pool:
        out = list(pool.map(run, CASES))
    for r in out:
        print({True: "noticed    ", False: "NOT NOTICED", None: "BAD CASE   "}[r["noticed"]], r["broken"], "|", r.get("first_failure") or r.get("error") or "")
    print(f"\n{sum(r['noticed'] is True for r in out)} of {len(out)} noticed")
    path = ROOT / "results" / "project-3" / "sabotage.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    main()
