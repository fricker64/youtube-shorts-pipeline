"""Single interface to the local LLM (qwen3:8b via Ollama).

All LLM reasoning in the pipeline goes through here so the model is swappable
from config.yaml. Uses Ollama's JSON-constrained output and defensively strips
qwen3's <think>...</think> reasoning before parsing.
"""

from __future__ import annotations

import json
import re
from typing import Any

import ollama

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class LLMError(RuntimeError):
    """Raised when the model cannot produce valid JSON after retries."""


class LLM:
    def __init__(self, cfg: dict):
        self.model = cfg["model"]
        self.host = cfg.get("host", "http://localhost:11434")
        self.temperature = cfg.get("temperature", 0.3)
        self.num_ctx = cfg.get("num_ctx", 8192)
        # How long Ollama keeps the model resident after a call. The pipeline
        # calls unload() once LLM work is done so the ~6GB model is freed before
        # the ffmpeg stages, instead of lingering for the default 5 minutes.
        self.keep_alive = cfg.get("keep_alive", "5m")
        self.client = ollama.Client(host=self.host)

    def complete_json(self, prompt: str, *, retries: int = 2) -> Any:
        """Return parsed JSON from the model. Retries on malformed output."""
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            raw = self._generate(prompt)
            try:
                return _extract_json(raw)
            except ValueError as e:
                last_err = e
                # On retry, nudge the model to emit only JSON.
                prompt = (
                    prompt
                    + "\n\nYour previous reply was not valid JSON. "
                    "Reply with ONLY the JSON, no prose, no markdown fences."
                )
        raise LLMError(f"Model did not return valid JSON after {retries + 1} tries: {last_err}")

    def _generate(self, prompt: str) -> str:
        resp = self.client.generate(
            model=self.model,
            prompt=prompt,
            format="json",
            think=False,  # ask qwen3 to skip its reasoning trace
            keep_alive=self.keep_alive,
            options={"temperature": self.temperature, "num_ctx": self.num_ctx},
        )
        return resp.get("response", "")

    def unload(self) -> None:
        """Evict the model from memory (keep_alive=0). Call after the last LLM
        stage so the video stages don't compete with a resident ~6GB model."""
        try:
            self.client.generate(model=self.model, prompt="", keep_alive=0)
        except Exception:
            pass  # best-effort: never let cleanup break the pipeline


def _extract_json(text: str) -> Any:
    """Strip <think> blocks / fences and parse the first JSON value found."""
    text = _THINK_RE.sub("", text).strip()
    # Drop markdown code fences if present.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Fall back to the first balanced { } or [ ] block.
    match = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
    if not match:
        raise ValueError(f"no JSON found in: {text[:200]!r}")
    return json.loads(match.group(1))
