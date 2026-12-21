"""One wrapper for every Groq call (free tier): model from config, temperature 0, JSON output,
timeout, retry on HTTP 429 using ``retry-after``, request/token counting and a disk cache keyed by
(model, prompt hash) so the same question is never paid for (in rate limit) twice.

Nothing here is needed for the offline index. Retrieval uses it only for the optional theme
expansion and the borderline yes/no check; if no key is configured both are simply skipped.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


class LLMUnavailable(Exception):
    """No API key, or the call kept failing: callers fall back to their non-LLM path."""


# model -> monotonic time until which it is rate-limited. Shared by every client in the process, so once
# one call learns that the daily quota is spent, the other speeches' calls skip Groq at once instead of
# each waiting through its own retries (measured before this: ~100 s to reach the quotes-only answer).
_BLOCKED: dict[str, float] = {}
DAILY_LIMIT_MARKERS = ("per day", "(tpd)", "(rpd)")


def blocked_for(model: str, clock: Callable[[], float] = time.monotonic) -> float:
    """Seconds left before ``model`` may be called again (0 when it is free)."""
    return max(0.0, _BLOCKED.get(model, 0.0) - clock())


@dataclass
class Usage:
    requests: int = 0
    cache_hits: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    retries: int = 0


@dataclass
class GroqClient:
    model: str
    api_key: str
    cache_path: Path | None = None
    timeout: float = 20.0
    max_retries: int = 3
    temperature: float = 0.0
    usage: Usage = field(default_factory=Usage)
    # injectable for tests: (model, messages, response_format, timeout) -> raw response object
    transport: Callable | None = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    # a 429 asking for a longer wait than this is not worth holding a user's request for
    max_wait: float = 8.0
    # a second model (own free quota) used when this one is out of quota or keeps failing
    fallback: "GroqClient | None" = None
    _cache: dict[str, str] | None = None

    # ------------------------------------------------------------------ cache
    def _load(self) -> dict[str, str]:
        if self._cache is None:
            self._cache = {}
            if self.cache_path and self.cache_path.exists():
                for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                    if line:
                        row = json.loads(line)
                        self._cache[row["key"]] = row["content"]
        return self._cache

    def _remember(self, key: str, content: str) -> None:
        self._load()[key] = content
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps({"key": key, "content": content}, ensure_ascii=False) + "\n")

    def key_for(self, messages: list[dict], salt: str = "") -> str:
        blob = json.dumps([self.model, self.temperature, messages, salt], ensure_ascii=False,
                          sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    # ------------------------------------------------------------------- call
    def _send(self, messages: list[dict]):
        if self.transport:
            return self.transport(self.model, messages, {"type": "json_object"}, self.timeout)
        from groq import Groq

        client = Groq(api_key=self.api_key, timeout=self.timeout, max_retries=0)
        extra = {}
        if self.model.startswith("openai/gpt-oss"):
            # Reasoning model: the summaries are short and fully grounded in a given quote, so long hidden
            # reasoning only burns the free-tier token budget (measured: ~130k tokens, 190 rate-limit
            # retries and ~52 s per theme at the default effort).
            extra = {"reasoning_effort": "low", "include_reasoning": False}
        return client.chat.completions.create(
            model=self.model, messages=messages, temperature=self.temperature,
            response_format={"type": "json_object"}, **extra)

    def chat_json(self, system: str, user: str, salt: str = "") -> dict:
        try:
            return self._chat_json_once(system, user, salt)
        except LLMUnavailable:
            if self.fallback is None:
                raise
            return self.fallback.chat_json(system, user, salt)

    def _chat_json_once(self, system: str, user: str, salt: str = "") -> dict:
        """Return the model's JSON object. Raises ``LLMUnavailable`` if it cannot be had.

        ``salt`` (e.g. the prompt version) is part of the cache key.
        """
        if not self.api_key and not self.transport:
            raise LLMUnavailable("no GROQ_API_KEY configured")
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        key = self.key_for(messages, salt)
        cached = self._load().get(key)
        if cached is not None:
            self.usage.cache_hits += 1
            return json.loads(cached)
        left = blocked_for(self.model, self.clock)
        if left > 0:
            raise LLMUnavailable(f"{self.model} is rate-limited for another {left:.0f} s")

        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                self.usage.requests += 1
                resp = self._send(messages)
                content = resp.choices[0].message.content
                data = json.loads(content)
                if not isinstance(data, dict):
                    raise ValueError("model did not return a JSON object")  # noqa: TRY004 - retried below
                u = getattr(resp, "usage", None)
                if u is not None:
                    self.usage.prompt_tokens += getattr(u, "prompt_tokens", 0) or 0
                    self.usage.completion_tokens += getattr(u, "completion_tokens", 0) or 0
                self._remember(key, json.dumps(data, ensure_ascii=False))
                return data
            except Exception as exc:  # noqa: BLE001 - SDK raises many types; all handled the same
                last = exc
                status = getattr(exc, "status_code", None)
                if isinstance(exc, ValueError):  # bad JSON: one more try may help, no waiting
                    wait = 0.0
                elif status == 429:
                    headers = getattr(getattr(exc, "response", None), "headers", {}) or {}
                    try:
                        wait = float(headers.get("retry-after", 2 ** attempt))
                    except (TypeError, ValueError):
                        wait = 2.0 ** attempt
                    daily = any(m in str(exc).lower() for m in DAILY_LIMIT_MARKERS)
                    if daily or wait > self.max_wait:
                        # quota spent: fail now so the caller shows the quotes-only answer, and tell
                        # the other clients (a daily limit with no retry-after: back off 10 minutes)
                        hold = wait if wait > self.max_wait or "retry-after" in headers else 600.0
                        _BLOCKED[self.model] = self.clock() + hold
                        break
                elif status is None or status >= 500:
                    wait = 2.0 ** attempt
                else:  # 4xx other than 429: retrying will not help
                    break
                if attempt < self.max_retries:
                    self.usage.retries += 1
                    self.sleep(min(wait, 30.0))
        raise LLMUnavailable(f"Groq call failed: {last}")


def make_client(cfg, data_dir: Path, role: str = "check", transport=None) -> GroqClient | None:
    """Client for the configured model, or None when no key is set (callers then skip LLM steps)."""
    model = cfg.models.llm_check if role == "check" else cfg.models.llm_generate
    if not (cfg.groq_api_key or transport) or not model or model.startswith("${"):
        return None
    # The free tier allows ~8,000 tokens a minute per model. A timeline makes one call per speech, so a call
    # may have to wait for the minute to roll over: the generator waits (up to 30 s) instead of giving up.
    patient = {"max_wait": 30.0, "max_retries": 4} if role != "check" else {}
    cache = data_dir / "cache" / "llm_cache.jsonl"
    fb = None
    if role != "check" and not transport:
        # The free tier also caps requests per day per model (100 for the main model). When it is spent,
        # the same prompt goes to a second model that has its own quota, so summaries keep working.
        fb_model = os.environ.get("POLICYTRAIL_LLM_GENERATE_FALLBACK", "openai/gpt-oss-20b")
        if fb_model and fb_model != model:
            fb = GroqClient(model=fb_model, api_key=cfg.groq_api_key, cache_path=cache, **patient)
    return GroqClient(model=model, api_key=cfg.groq_api_key, cache_path=cache, transport=transport,
                      fallback=fb, **patient)
