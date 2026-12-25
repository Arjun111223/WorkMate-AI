"""Client for any OpenAI-compatible chat-completions API (default: Google Gemini).

Supports plain chat, JSON replies, tool (function) calling, embeddings,
image understanding and audio transcription.  Retries on rate limits and
server errors, and can be cancelled between attempts.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
API_KEY_ENV = "WORKMATE_API_KEY"
# Preferred models, most preferred first.  The first one the account offers is used; if it
# is retired or overloaded, the next one takes over automatically.
MODEL_PREFERENCE = ["gemini-3.5-flash", "gemini-3-flash-preview", "gemini-3.5-flash-lite",
                    "gemini-3.1-flash-lite-preview", "gemini-flash-lite-latest", "gemini-flash-latest",
                    "gemini-2.5-flash"]
EMBED_PREFERENCE = ["gemini-embedding-001", "gemini-embedding-2", "text-embedding-004"]
FALLBACK_RETRIES = 1          # retries on one model before switching to the next


class LLMError(RuntimeError):
    pass


class LLMCancelled(LLMError):
    pass


class ModelUnavailable(LLMError):
    """The model does not exist or is no longer offered to this account."""


class Overloaded(LLMError):
    """The model kept answering 'busy' / rate-limited after retrying."""


def resolve_api_key() -> str | None:
    """Key from the process environment, or from the user's Windows environment
    (so a key set after WorkMate started is found without restarting)."""
    key = os.environ.get(API_KEY_ENV, "").strip()
    if key:
        return key
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                val, _ = winreg.QueryValueEx(k, API_KEY_ENV)
                return str(val).strip() or None
        except OSError:
            return None
    return None


@dataclass
class LLMConfig:
    base_url: str = DEFAULT_BASE_URL
    model: str = ""              # empty = choose automatically
    timeout: float = 90.0
    max_retries: int = 4


def candidate_models(available: list[str], preferred: list[str] = MODEL_PREFERENCE) -> list[str]:
    """Usable chat models in order of preference."""
    names = [m.split("/", 1)[-1] for m in available]
    out = [p for p in preferred if p in names]
    flash = sorted((n for n in names if "flash" in n and n not in out
                    and not any(x in n for x in ("image", "tts", "live", "audio", "transcribe", "banana"))),
                   reverse=True)
    out += flash
    if not out and names:
        out = names[:1]
    return out


def pick_model(available: list[str], preferred: list[str] = MODEL_PREFERENCE) -> str | None:
    c = candidate_models(available, preferred)
    return c[0] if c else None


def parse_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating code fences and stray prose."""
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start, end = text.find(open_c), text.rfind(close_c)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError("The model did not return valid JSON")


class LLMClient:
    def __init__(self, config: LLMConfig | None = None, api_key: str | None = None,
                 transport: httpx.BaseTransport | None = None):
        self.config = config or LLMConfig()
        self._api_key = api_key
        self._transport = transport
        self._model: str | None = self.config.model or None      # model in use (for display)
        self._pinned: str | None = self.config.model or None     # chosen by the user in Settings
        self._candidates: list[str] | None = None
        self._bad: dict[str, float] = {}      # model -> time it may be tried again
        self._embed_model: str | None = None
        self.calls = 0

    # ------------------------------------------------------------------ setup
    @property
    def api_key(self) -> str | None:
        return self._api_key or resolve_api_key()

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def _client(self) -> httpx.Client:
        key = self.api_key
        if not key:
            raise LLMError(f"No API key. Set the {API_KEY_ENV} environment variable.")
        return httpx.Client(base_url=self.config.base_url.rstrip("/") + "/",
                            headers={"Authorization": f"Bearer {key}"},
                            timeout=self.config.timeout, transport=self._transport)

    def list_models(self) -> list[str]:
        with self._client() as c:
            r = c.get("models")
            if r.status_code >= 400:
                raise LLMError(f"Could not list models ({r.status_code}): {r.text[:200]}")
            return [m["id"] for m in r.json().get("data", [])]

    def candidates(self) -> list[str]:
        if self._candidates is None:
            try:
                self._candidates = candidate_models(self.list_models())
            except LLMCancelled:
                raise
            except LLMError as exc:
                log.warning("Could not list models (%s); using the built-in preference list", exc)
                self._candidates = list(MODEL_PREFERENCE)
        now = time.monotonic()
        return [m for m in self._candidates if self._bad.get(m, 0) <= now]

    @property
    def model(self) -> str:
        """The user's pinned model if it is healthy, else the best healthy candidate."""
        if self._pinned and self._bad.get(self._pinned, 0) <= time.monotonic():
            m = self._pinned
        else:
            c = self.candidates()
            m = c[0] if c else (self._pinned or MODEL_PREFERENCE[0])
        if m != self._model:
            log.info("Using model %s", m)
            self._model = m
        return m

    def set_model(self, model: str) -> None:
        self._pinned = model or None
        self._model = self._pinned
        self._bad.clear()

    def _next_model(self, failed: str, reason: str, retired: bool = False) -> str | None:
        self._bad[failed] = float("inf") if retired else time.monotonic() + 600   # busy: retry in 10 min
        nxt = next((m for m in self.candidates() if m != failed), None)
        if nxt:
            log.warning("Model %s %s; switching to %s", failed, reason, nxt)
        return nxt

    # ---------------------------------------------------------------- request
    def _post(self, path: str, payload: dict, cancel: Callable[[], bool] | None = None,
              retries: int | None = None) -> dict:
        retries = self.config.max_retries if retries is None else retries
        delay = 2.0
        last = ""
        busy = False
        for attempt in range(retries + 1):
            if cancel and cancel():
                raise LLMCancelled("cancelled")
            try:
                with self._client() as c:
                    self.calls += 1
                    r = c.post(path, json=payload)
            except httpx.HTTPError as exc:
                last = f"network error: {exc}"
            else:
                if r.status_code < 400:
                    return r.json()
                last = f"HTTP {r.status_code}: {r.text[:300]}"
                low = r.text.lower()
                if r.status_code == 404 or (r.status_code == 400 and "model" in low and any(
                        w in low for w in ("not found", "no longer available", "not supported", "unsupported"))):
                    raise ModelUnavailable(last)
                if r.status_code not in (408, 429, 500, 502, 503, 504):
                    raise LLMError(last)
                busy = r.status_code in (429, 503)
                ra = r.headers.get("retry-after")
                if ra and ra.replace(".", "", 1).isdigit():
                    delay = max(delay, min(float(ra), 60.0))
            if attempt < retries:
                log.warning("LLM request failed (%s); retrying in %.0fs", last, delay)
                end = time.monotonic() + delay
                while time.monotonic() < end:
                    if cancel and cancel():
                        raise LLMCancelled("cancelled")
                    time.sleep(0.2)
                delay = min(delay * 2, 40.0)
        if busy or "timed out" in last:
            raise Overloaded(f"The AI service is busy ({last})")
        raise LLMError(f"The AI service is unavailable ({last})")

    def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False,
             temperature: float = 0.2, max_tokens: int | None = None,
             cancel: Callable[[], bool] | None = None) -> dict:
        """Returns the assistant message dict ({"content", "tool_calls"?})."""
        payload: dict[str, Any] = {"messages": messages, "temperature": temperature}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if max_tokens:
            payload["max_tokens"] = max_tokens
        while True:
            model = self.model
            payload["model"] = model
            others = any(m != model for m in self.candidates())
            try:
                data = self._post("chat/completions", payload, cancel,
                                  retries=FALLBACK_RETRIES if others else None)
                break
            except ModelUnavailable:
                if not self._next_model(model, "is not available to this account", retired=True):
                    raise
            except Overloaded:
                if not self._next_model(model, "is overloaded"):
                    raise
        try:
            return data["choices"][0]["message"]
        except (KeyError, IndexError) as exc:
            raise LLMError(f"Unexpected reply from the AI service: {str(data)[:200]}") from exc

    def chat_json(self, messages: list[dict], cancel: Callable[[], bool] | None = None,
                  temperature: float = 0.1) -> Any:
        msg = self.chat(messages, json_mode=True, temperature=temperature, cancel=cancel)
        try:
            return parse_json(msg.get("content") or "")
        except LLMError:
            retry = messages + [{"role": "assistant", "content": msg.get("content") or ""},
                                {"role": "user", "content": "That was not valid JSON. Reply with the JSON only."}]
            msg = self.chat(retry, json_mode=True, temperature=0.0, cancel=cancel)
            return parse_json(msg.get("content") or "")

    def text(self, messages: list[dict], cancel: Callable[[], bool] | None = None, temperature: float = 0.3) -> str:
        return (self.chat(messages, temperature=temperature, cancel=cancel).get("content") or "").strip()

    # ------------------------------------------------------------ multimodal
    def describe_image(self, png: bytes, question: str, cancel: Callable[[], bool] | None = None) -> str:
        b64 = base64.b64encode(png).decode()
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}]}]
        return self.text(msgs, cancel=cancel, temperature=0.1)

    def transcribe(self, wav: bytes, cancel: Callable[[], bool] | None = None) -> str:
        b64 = base64.b64encode(wav).decode()
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": "Transcribe this speech exactly. Reply with the transcript only, no quotes. "
                                     "If there is no speech, reply with an empty string."},
            {"type": "input_audio", "input_audio": {"data": b64, "format": "wav"}}]}]
        out = self.text(msgs, cancel=cancel, temperature=0.0)
        return out.strip().strip('"')

    # ------------------------------------------------------------- embeddings
    def embed(self, texts: list[str], cancel: Callable[[], bool] | None = None) -> list[list[float]]:
        models = [self._embed_model] if self._embed_model else EMBED_PREFERENCE
        err: Exception | None = None
        for m in models:
            try:
                data = self._post("embeddings", {"model": m, "input": texts}, cancel)
                self._embed_model = m
                return [d["embedding"] for d in sorted(data["data"], key=lambda d: d.get("index", 0))]
            except LLMCancelled:
                raise
            except LLMError as exc:
                err = exc
        raise LLMError(f"Embeddings unavailable: {err}")
