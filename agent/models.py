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


@dataclass
class Usage:
    model: str
    seconds: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0

    def add(self, other: "Usage") -> None:
        self.seconds += other.seconds
        self.prompt_tokens += other.prompt_tokens
        self.output_tokens += other.output_tokens
        self.calls += other.calls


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


def make_model(name: str):
    """The model class for the configured provider (MODEL_PROVIDER: "ollama" or "bedrock")."""
    if os.environ.get("MODEL_PROVIDER", "ollama") == "bedrock":
        return BedrockModel(name)
    return OllamaModel(name)

