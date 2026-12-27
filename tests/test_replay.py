"""The readings a real model produced in the measured run, played back through today's code.
No model needed, so this runs on every change. Any decision that moves fails the build."""
import json
from datetime import date

import pytest

from agent.checks import Policy
from agent.run import process

from .fakes import ROOT, TRUTH, FakeDb, FakeOdoo, RecordedModel

RUNS = {"test": "measured-run-1", "practice": "practice-1"}


@pytest.mark.parametrize("split", RUNS)
def test_decisions_do_not_move(split):
    recorded = {r["id"]: r for r in json.loads((ROOT / "results" / RUNS[split] / "results.json").read_text("utf-8"))}
    erp, wrong = FakeOdoo(FakeDb()), []
    for t in (t for t in TRUTH if t["split"] == split):
        was = recorded[t["id"]]
        m = RecordedModel(was["raw"])
        res = process(ROOT / t["file"], erp, m, m, m, Policy(), 2, today=date(2026, 12, 25))
        codes = lambda rs: sorted({r.split(":")[0] for r in rs})
        if res.decision != was["decision"] or codes(res.reasons) != codes(was["reasons"]):
            wrong.append((t["id"], t["category"], was["decision"], codes(was["reasons"]), res.decision, res.reasons))
        assert res.decision == t["expected_decision"], (t["id"], res.reasons)
    assert not wrong
