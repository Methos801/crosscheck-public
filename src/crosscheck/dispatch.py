"""Talk to a model endpoint: optional load, chat, structured-output fallback.

kinds:
  lmstudio  OpenAI-compatible chat; models that are not loaded are loaded explicitly with
            the context length Crosscheck needs (JIT loading can pick a tiny default
            context and silently truncate the packet).
  ollama    native /api/chat, so num_ctx is honoured (the OpenAI-compatible route ignores it).
  openai    any OpenAI-compatible server (oMLX, llama.cpp, vLLM, Jan, ...).
"""
from __future__ import annotations

import threading

from . import config as cfgmod
from . import ledger, net, slots
from .discovery import _root
from .prompts import FINDING_SCHEMA


class RouteError(Exception):
    """The route itself failed (connection, timeout, 5xx). Try another route."""


class CapacityError(RouteError):
    """The server cannot hold this model now (out of memory). Do not retry this route."""


def _is_capacity(exc: net.HttpError) -> bool:
    text = str(exc).lower()
    return exc.status == 507 or ("memory" in text and any(
        w in text for w in ("exceed", "insufficient", "out of memory", "not enough", "oom")))


class Route:
    def __init__(self, spec: dict, env: dict[str, str], timeout: float, max_tokens: int):
        self.spec = spec
        self.key = env.get(spec["api_key_env"]) if spec.get("api_key_env") else None
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.structured = spec.get("structured_output", "auto")
        self._load_lock = threading.Lock()
        self._loaded = spec.get("status") != "loadable"
        self.failures = 0
        self.dead = False
        self.name = f"{spec['endpoint']}/{spec['model']}"
        # thinking: "auto" leaves the model alone; "off" asks Qwen-style models to skip
        # reasoning (chat_template_kwargs + the /no_think soft switch). Servers that reject
        # chat_template_kwargs are retried without it, once, and remembered.
        self.thinking = spec.get("thinking") or spec.get("profile", {}).get("thinking", "auto")
        self._template_kwargs_ok = True

    # ------------------------------------------------------------------ loading
    def ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._load_lock:
            if self._loaded:
                return
            if self.spec.get("kind") != "lmstudio":
                self._loaded = True  # ollama loads on demand with num_ctx
                return
            # LM Studio's load endpoint starts a NEW instance even when one is resident, so
            # two sessions that both saw the model as loadable would load it twice (and a
            # sudden second copy is the memory spike that destabilises a machine). One load
            # at a time per server, machine-wide, and re-check what is resident first.
            lock_dir = cfgmod.home_dir() / "loads" / slots.endpoint_key(self.spec["base_url"])
            lock_dir.mkdir(parents=True, exist_ok=True)
            try:
                with ledger.locked(lock_dir, timeout=max(self.timeout, 300), subdir=False):
                    resident = self._resident_context()
                    if resident is not None:
                        if 0 < resident < int(self.spec["context"]):
                            self.spec["context"] = resident
                        self._loaded = True
                        return
                    self._load()
            except TimeoutError as exc:
                raise RouteError(f"load lock for {self.name}: {exc}") from None

    def _load(self) -> None:
        body = {"model": self.spec["model"], "context_length": int(self.spec["context"]),
                "echo_load_config": True}
        try:
            resp = net.request_json("POST", _root(self.spec["base_url"]) + "/api/v1/models/load",
                                    body=body, api_key=self.key, timeout=max(self.timeout, 300))
        except net.HttpError as exc:
            if _is_capacity(exc):
                raise CapacityError(f"load failed for {self.name}: {exc}") from None
            raise RouteError(f"load failed for {self.name}: {exc}") from None
        cfg = (resp or {}).get("load_config") or {}
        got = cfg.get("context_length")
        if isinstance(got, int) and got < int(self.spec["context"]):
            self.spec["context"] = got  # trust what was actually loaded
        self._loaded = True

    def _resident_context(self) -> int | None:
        """Context of an already-loaded instance of this model (0 if loaded but unknown),
        or None if it is not loaded or the server cannot say."""
        root = _root(self.spec["base_url"])
        model = self.spec["model"]
        try:
            data = net.request_json("GET", root + "/api/v1/models", api_key=self.key, timeout=10)
            for m in (data or {}).get("models", []) or []:
                if not isinstance(m, dict):
                    continue
                inst = [i for i in (m.get("loaded_instances") or []) if isinstance(i, dict)]
                if m.get("key") == model or any(i.get("id") == model for i in inst):
                    if not inst:
                        return None
                    ctx = [i.get("config", {}).get("context_length") for i in inst
                           if isinstance(i.get("config"), dict)]
                    ctx = [c for c in ctx if isinstance(c, int)]
                    return max(ctx) if ctx else 0
            return None
        except net.HttpError:
            pass
        try:  # LM Studio before the v1 API
            data = net.request_json("GET", root + "/api/v0/models", api_key=self.key, timeout=10)
            for m in (data or {}).get("data", []) or []:
                if isinstance(m, dict) and m.get("id") == model:
                    if m.get("state") != "loaded":
                        return None
                    c = m.get("loaded_context_length")
                    return c if isinstance(c, int) else 0
        except net.HttpError:
            pass
        return None

    # ------------------------------------------------------------------ chat
    def chat(self, messages: list[dict]) -> str:
        """Retry a length-limited review once when a larger output budget is available."""
        text, finish = self._chat(messages, self.max_tokens)
        if finish == "length":
            retry_tokens = min(self.max_tokens * 2, 16384)
            if retry_tokens <= self.max_tokens:
                raise ValueError(f"review reached its {self.max_tokens}-token output limit")
            text, finish = self._chat(messages, retry_tokens)
            if finish == "length":
                raise ValueError(f"review retry reached its {retry_tokens}-token output limit")
        return text

    def _apply_thinking(self, messages: list[dict]) -> list[dict]:
        if self.thinking != "off" or not messages:
            return messages
        msgs = [dict(m) for m in messages]
        if "/no_think" not in msgs[-1]["content"]:
            msgs[-1]["content"] = msgs[-1]["content"] + "\n\n/no_think"
        return msgs

    def _chat(self, messages: list[dict], max_tokens: int) -> tuple[str, str | None]:
        self.ensure_loaded()
        kind = self.spec.get("kind")
        extra = dict(self.spec.get("profile", {}).get("extra_body") or {})
        messages = self._apply_thinking(messages)
        if kind == "ollama":
            body = {"model": self.spec["model"], "messages": messages, "stream": False,
                    "options": {"num_ctx": int(self.spec["context"]), "temperature": 0.1,
                                "num_predict": max_tokens}, **extra}
            if self.thinking == "off":
                body.setdefault("think", False)
            if self.structured in ("auto", "json_schema"):
                body["format"] = FINDING_SCHEMA
            try:
                resp = net.request_json("POST", _root(self.spec["base_url"]) + "/api/chat",
                                        body=body, api_key=self.key, timeout=self.timeout)
            except net.HttpError as exc:
                self._raise_route(exc)
            finish = "length" if (resp or {}).get("done_reason") == "length" else None
            return ((resp or {}).get("message") or {}).get("content", ""), finish
        body = {"model": self.spec["model"], "messages": messages, "temperature": 0.1,
                "max_tokens": max_tokens, "stream": False, **extra}
        if self.thinking == "off" and self._template_kwargs_ok:
            body.setdefault("chat_template_kwargs", {"enable_thinking": False})
        if self.structured in ("auto", "json_schema"):
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "review", "strict": False, "schema": FINDING_SCHEMA}}
        elif self.structured == "json_object":
            body["response_format"] = {"type": "json_object"}
        return self._send(body)

    def _send(self, body: dict) -> tuple[str, str | None]:
        """POST an OpenAI-style body; drop fields the server rejects (once each) and
        remember that for later requests on this route."""
        while True:
            try:
                resp = net.request_json("POST", self.spec["base_url"] + "/chat/completions",
                                        body=body, api_key=self.key, timeout=self.timeout)
            except net.HttpError as exc:
                if exc.status in (400, 422) and "chat_template_kwargs" in body:
                    self._template_kwargs_ok = False
                    body.pop("chat_template_kwargs")
                    continue
                if exc.status in (400, 422) and "response_format" in body:
                    self.structured = "none"
                    body.pop("response_format")
                    continue
                self._raise_route(exc)
            choice = ((resp or {}).get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            return (msg.get("content") or msg.get("reasoning_content") or "",
                    choice.get("finish_reason"))

    def _raise_route(self, exc: net.HttpError):
        if _is_capacity(exc):
            raise CapacityError(f"{self.name}: no memory for this model: {exc}") from None
        if exc.status is None or exc.status >= 500 or exc.status in (408, 429):
            raise RouteError(f"{self.name}: {exc}") from None
        raise RouteError(f"{self.name}: request rejected: {exc}") from None
