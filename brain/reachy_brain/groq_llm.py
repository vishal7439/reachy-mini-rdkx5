"""Groq as the online brain (added in 0.3; the only online brain since 0.3.1).

Groq writes the robot's replies through the same OpenAI-style chat API as the local
llama-server. The robot still hears you with SenseVoice and speaks with the Piper voice on the
X5; only the reply is written online. When Groq cannot answer (no internet, its rate limit, a
refused key), the local Qwen writes that reply instead (in auto mode), and Groq is tried again
after a pause.

The API key is sent only to Groq, in the Authorization header. It is never logged.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from .config import Config

NETWORK_RETRY_S = 20.0   # no internet or Groq unreachable
LIMIT_RETRY_S = 60.0     # HTTP 429 without a Retry-After header
SERVER_RETRY_S = 30.0    # HTTP 5xx
REFUSED_RETRY_S = 600.0  # bad key, unknown model, refused request: needs a fix in brain.env


class OnlineLlmFailed(Exception):
    """Groq gave no reply. ``retry_s`` is how long to wait before asking it again."""

    def __init__(self, reason: str, retry_s: float) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retry_s = retry_s


class GroqLlm:
    name = "Groq"

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.last_error = ""
        self._retry_at = 0.0

    # ------------------------------------------------------------------ state

    @property
    def model(self) -> str:
        return self.cfg.groq_model

    def has_key(self) -> bool:
        return bool(self.cfg.groq_api_key.strip())

    def ready(self) -> bool:
        """True when Groq should be asked now (it has a key and is not in a pause)."""
        return self.has_key() and time.monotonic() >= self._retry_at

    def wait_s(self) -> float:
        return max(0.0, self._retry_at - time.monotonic())

    def succeeded(self) -> None:
        self.last_error = ""
        self._retry_at = 0.0

    def failed(self, failure: OnlineLlmFailed) -> None:
        self.last_error = failure.reason
        self._retry_at = time.monotonic() + failure.retry_s

    # ------------------------------------------------------------------ request

    def url(self) -> str:
        return self.cfg.groq_url.rstrip("/") + "/chat/completions"

    def headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.cfg.groq_api_key.strip()}"}

    def body(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "model": self.cfg.groq_model,
            "messages": messages,
            "stream": True,
            "max_completion_tokens": self.cfg.groq_max_tokens,
            "temperature": self.cfg.groq_temperature,
        }
        effort = self.cfg.groq_reasoning_effort
        if self.cfg.groq_model.startswith("openai/gpt-oss"):
            # gpt-oss models think before they answer: keep it short, and don't send the
            # thinking back, only the answer. They accept low, medium or high.
            body["reasoning_effort"] = effort if effort in ("low", "medium", "high") else "low"
            body["include_reasoning"] = False
        elif self.cfg.groq_model.startswith("qwen/"):
            # Qwen on Groq (0.3.1): "none" switches the thinking step off, the fastest choice;
            # "hidden" makes sure no thinking text ever reaches the voice.
            if effort in ("none", "default", "low", "medium", "high"):
                body["reasoning_effort"] = effort
            body["reasoning_format"] = "hidden"
        return body

    # ------------------------------------------------------------------ errors

    @staticmethod
    def refused(status: int, detail: str, retry_after: Optional[str]) -> OnlineLlmFailed:
        """Turn an HTTP error from Groq into a short reason and a pause."""
        detail = " ".join(detail.split())[:160]
        if status == 429:
            wait = LIMIT_RETRY_S
            try:
                if retry_after:
                    wait = max(5.0, min(float(retry_after), 3600.0))
            except ValueError:
                pass
            return OnlineLlmFailed(f"Groq limit reached (HTTP 429); trying again in {wait:.0f} s", wait)
        if status in (401, 403):
            return OnlineLlmFailed(f"Groq refused the API key (HTTP {status}); check GROQ_API_KEY in brain.env",
                                   REFUSED_RETRY_S)
        if status >= 500:
            return OnlineLlmFailed(f"Groq server error (HTTP {status})", SERVER_RETRY_S)
        return OnlineLlmFailed(f"Groq refused the request (HTTP {status}): {detail}; "
                               "check GROQ_MODEL in brain.env", REFUSED_RETRY_S)

    @staticmethod
    def unreachable(error: str) -> OnlineLlmFailed:
        return OnlineLlmFailed(f"Cannot reach Groq: {error}", NETWORK_RETRY_S)
