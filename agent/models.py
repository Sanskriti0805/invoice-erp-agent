"""The one place that talks to a language model.

Everything else calls `Model.read(...)` and gets back a dict plus usage figures, so a second
provider (a cloud API, another local runtime) is a new class here and nothing else changes.
"""
import base64
import json
import os
import time
from dataclasses import dataclass, field

import requests

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")


# US dollars per million tokens (input, output), standard paid tier. Read from
# https://ai.google.dev/gemini-api/docs/pricing on 27 Dec 2026. Output includes thinking tokens.
# gemini-3.8-flash doubles to (1.50, 7.50) on 1 Jan 2027: update the row, do not add a second one.
PRICES = {"gemini-3.5-flash-lite": (0.30, 2.50), "gemini-3.8-flash": (0.75, 3.75)}


def log_request(provider: str, usage: "Usage", purpose: str) -> None:
    """One line per model request, if REQUEST_LOG names a file. Never the prompt or the answer."""
    path = os.environ.get("REQUEST_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "provider": provider,
                                "model": usage.model, "purpose": purpose, "seconds": round(usage.seconds, 2),
                                "input_tokens": usage.prompt_tokens, "output_tokens": usage.output_tokens,
                                "cost_usd": None if usage.cost_usd is None else round(usage.cost_usd, 6)}) + "\n")


@dataclass
class Usage:
    model: str
    seconds: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    cost_usd: float | None = None       # at the provider's list price; None for a local model

    def add(self, other: "Usage") -> None:
        self.seconds += other.seconds
        self.prompt_tokens += other.prompt_tokens
        self.output_tokens += other.output_tokens
        self.calls += other.calls
        if other.cost_usd is not None:
            self.cost_usd = (self.cost_usd or 0.0) + other.cost_usd


class ModelError(RuntimeError):
    """The model did not return usable JSON. The caller holds the invoice for a human."""


@dataclass
class OllamaModel:
    name: str
    num_ctx: int = 8192
    timeout: int = 600
    options: dict = field(default_factory=dict)

    def read(self, prompt: str, schema: dict, image_png: bytes | None = None) -> tuple[dict, Usage]:
        """Ask for JSON that fits `schema`."""
        content, usage = self._chat(prompt, image_png, schema)
        try:
            return json.loads(content), usage
        except json.JSONDecodeError as e:
            raise ModelError(f"{self.name}: output was not JSON: {e}") from e

    def transcribe(self, image_png: bytes, prompt: str = "Text Recognition:") -> tuple[str, Usage]:
        """Plain text of a page image, for OCR models."""
        return self._chat(prompt, image_png, None)

    def _chat(self, prompt: str, image_png: bytes | None, schema: dict | None) -> tuple[str, Usage]:
        message = {"role": "user", "content": prompt}
        if image_png is not None:
            message["images"] = [base64.b64encode(image_png).decode()]
        body = {
            "model": self.name,
            "messages": [message],
            "stream": False,
            "think": False,
            "keep_alive": "10m",
            "options": {"temperature": 0, "seed": 0, "num_ctx": self.num_ctx, **self.options},
        }
        if schema is not None:
            body["format"] = schema    # constrain the output to this JSON schema
        t0 = time.perf_counter()
        try:
            r = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=self.timeout)
            if r.status_code == 400 and "think" in r.text:   # model has no thinking switch
                body.pop("think")
                r = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=self.timeout)
        except requests.RequestException as e:               # model server down or too slow
            raise ModelError(f"{self.name}: {type(e).__name__}") from e
        seconds = time.perf_counter() - t0
        if r.status_code != 200:
            raise ModelError(f"{self.name}: HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        usage = Usage(self.name, seconds, data.get("prompt_eval_count", 0), data.get("eval_count", 0), 1)
        log_request("ollama", usage, "read" if schema else "ocr")
        try:
            return data["message"]["content"], usage
        except KeyError as e:
            raise ModelError(f"{self.name}: no message in the response") from e


@dataclass
class BedrockModel:
    """A model served by Amazon Bedrock inside the caller's own AWS account.

    Used where there is no local GPU. Credentials come from the machine's IAM role; nothing is
    configured here but the model id and the region."""
    name: str
    region: str | None = None
    max_tokens: int = 2000

    def __post_init__(self):
        import boto3                                    # only needed with this provider
        from botocore.config import Config
        self._client = boto3.client("bedrock-runtime", region_name=self.region or os.environ.get("AWS_REGION"),
                                    config=Config(read_timeout=120, retries={"max_attempts": 3, "mode": "standard"}))

    def read(self, prompt: str, schema: dict, image_png: bytes | None = None) -> tuple[dict, Usage]:
        """Ask for JSON that fits `schema`, by making the model call one tool whose input is that schema."""
        content = [{"text": prompt}]
        if image_png is not None:
            content.append({"image": {"format": "png", "source": {"bytes": image_png}}})
        t0 = time.perf_counter()
        try:
            resp = self._client.converse(
                modelId=self.name,
                messages=[{"role": "user", "content": content}],
                inferenceConfig={"maxTokens": self.max_tokens},
                toolConfig={"tools": [{"toolSpec": {"name": "record_invoice",
                                                    "description": "Record the fields copied from the invoice.",
                                                    "inputSchema": {"json": schema}}}],
                            "toolChoice": {"tool": {"name": "record_invoice"}}})
        except Exception as e:                          # throttling, no access, network: all "try later"
            raise ModelError(f"{self.name}: {type(e).__name__}: {str(e)[:200]}") from e
        usage = Usage(self.name, time.perf_counter() - t0, resp.get("usage", {}).get("inputTokens", 0),
                      resp.get("usage", {}).get("outputTokens", 0), 1)
        for block in resp.get("output", {}).get("message", {}).get("content", []):
            if "toolUse" in block:
                return block["toolUse"]["input"], usage
        raise ModelError(f"{self.name}: the reply did not contain the structured fields")

    def ping(self) -> None:
        """The cheapest possible real call: proves credentials, region and model access."""
        try:
            self._client.converse(modelId=self.name, messages=[{"role": "user", "content": [{"text": "ok"}]}],
                                  inferenceConfig={"maxTokens": 1})
        except Exception as e:
            raise ModelError(f"{self.name}: {type(e).__name__}: {str(e)[:200]}") from e


@dataclass
class GeminiModel:
    """A model behind Google's Gemini API. The key is read from GEMINI_API_KEY and sent as a header.

    On the free tier Google may use what is sent to improve its products: synthetic invoices only."""
    name: str
    timeout: int = 120
    tries: int = 5
    max_wait: float = 65.0              # the free tier's per-minute limit clears within a minute

    URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def _headers(self) -> dict:
        key = os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise ModelError(f"{self.name}: GEMINI_API_KEY is not set")
        return {"x-goog-api-key": key}

    def generate(self, contents: list[dict], purpose: str, schema: dict | None = None, **extra) -> tuple[dict, Usage]:
        """One generateContent call. Waits out rate limits; `seconds` is the successful attempt only."""
        body = {"contents": contents, "generationConfig": {"temperature": 0}, **extra}
        if schema is not None:
            body["generationConfig"] |= {"responseMimeType": "application/json", "responseJsonSchema": schema}
        why = ""
        for attempt in range(self.tries):
            t0 = time.perf_counter()
            try:
                r = requests.post(f"{self.URL}/{self.name}:generateContent", json=body, headers=self._headers(),
                                  timeout=self.timeout)
            except requests.RequestException as e:
                why = type(e).__name__
                time.sleep(2 ** attempt)
                continue
            seconds = time.perf_counter() - t0
            if r.status_code == 200:
                data = r.json()
                m = data.get("usageMetadata", {})
                usage = Usage(self.name, seconds, m.get("promptTokenCount", 0),
                              m.get("candidatesTokenCount", 0) + m.get("thoughtsTokenCount", 0), 1)
                if self.name in PRICES:
                    pin, pout = PRICES[self.name]
                    usage.cost_usd = (usage.prompt_tokens * pin + usage.output_tokens * pout) / 1e6
                log_request("gemini", usage, purpose)
                return data, usage
            err = r.json().get("error", {}) if "json" in r.headers.get("content-type", "") else {}
            why = f"HTTP {r.status_code}: {str(err.get('message', ''))[:200]}"
            if r.status_code not in (429, 500, 503) or "PerDay" in json.dumps(err):
                break                                   # a daily limit does not clear by waiting a minute
            wait = next((float(d["retryDelay"].rstrip("s")) for d in err.get("details", []) if "retryDelay" in d), 2 ** attempt * 3)
            time.sleep(min(wait + 1, self.max_wait))
        raise ModelError(f"{self.name}: {why}")

    def read(self, prompt: str, schema: dict, image_png: bytes | None = None) -> tuple[dict, Usage]:
        parts = [{"text": prompt}]
        if image_png is not None:
            parts.append({"inlineData": {"mimeType": "image/png", "data": base64.b64encode(image_png).decode()}})
        data, usage = self.generate([{"role": "user", "parts": parts}], "read", schema)
        try:
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))
            return json.loads(text), usage
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise ModelError(f"{self.name}: no usable JSON in the reply ({type(e).__name__})") from e

    def ping(self) -> None:
        """Free: asks for the model's description. Proves the key and the model name, not the quota."""
        try:
            r = requests.get(f"{self.URL}/{self.name}", headers=self._headers(), timeout=10)
        except requests.RequestException as e:
            raise ModelError(f"{self.name}: {type(e).__name__}") from e
        if r.status_code != 200:
            raise ModelError(f"{self.name}: HTTP {r.status_code}")


def make_model(name: str):
    """The model class for the configured provider (MODEL_PROVIDER: "ollama", "gemini" or "bedrock")."""
    if os.environ.get("MODEL_PROVIDER") == "gemini":
        return GeminiModel(name)
    if os.environ.get("MODEL_PROVIDER", "ollama") == "bedrock":
        return BedrockModel(name)
    return OllamaModel(name)

