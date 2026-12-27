"""The Gemini client against a pretend server: cost, rate limits, and never leaking the key."""
import json

import pytest

from agent import models
from agent.models import GeminiModel, ModelError


class Reply:
    def __init__(self, status, body): self.status_code, self._b, self.headers = status, body, {"content-type": "application/json"}
    def json(self): return self._b


OK = {"candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}, {"text": '{"a": "1"}'}]}}],
      "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 300, "thoughtsTokenCount": 100}}
BUSY = {"error": {"message": "quota", "details": [{"retryDelay": "7s"}, {"quotaId": "RequestsPerMinute"}]}}
DAY = {"error": {"message": "quota", "details": [{"retryDelay": "7s"}, {"quotaId": "GenerateRequestsPerDayPerProject"}]}}


@pytest.fixture
def server(monkeypatch, tmp_path):
    log = {"sent": [], "slept": [], "file": tmp_path / "requests.jsonl"}
    monkeypatch.setenv("GEMINI_API_KEY", "secret-key")
    monkeypatch.setenv("REQUEST_LOG", str(log["file"]))
    monkeypatch.setattr(models.time, "sleep", log["slept"].append)
    def use(*replies):
        it = iter(replies)
        monkeypatch.setattr(models.requests, "post", lambda url, **kw: (log["sent"].append((url, kw)), next(it))[1])
        return log
    return use


def test_reads_json_and_prices_thinking_tokens(server):
    log = server(Reply(200, OK))
    raw, u = GeminiModel("gemini-3.5-flash-lite").read("p", {"type": "object"}, b"png")
    assert raw == {"a": "1"} and u.output_tokens == 400
    assert u.cost_usd == pytest.approx((1000 * 0.30 + 400 * 2.50) / 1e6)
    url, kw = log["sent"][0]
    assert "secret-key" not in url and kw["headers"]["x-goog-api-key"] == "secret-key"
    line = json.loads(log["file"].read_text())
    assert line["cost_usd"] == pytest.approx(0.0013) and "secret" not in log["file"].read_text()


def test_waits_out_a_per_minute_limit(server):
    log = server(Reply(429, BUSY), Reply(200, OK))
    GeminiModel("gemini-3.5-flash-lite").read("p", {})
    assert log["slept"] == [8.0]


def test_a_daily_limit_fails_at_once(server):
    log = server(Reply(429, DAY))
    with pytest.raises(ModelError):
        GeminiModel("gemini-3.5-flash-lite").read("p", {})
    assert log["slept"] == []


def test_no_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ModelError, match="GEMINI_API_KEY"):
        GeminiModel("x").read("p", {})
