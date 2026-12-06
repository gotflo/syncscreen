"""Model providers behind one small interface.

* ``AnthropicProvider``: Claude through the official ``anthropic`` SDK (online).
* ``OllamaProvider``: any model served by Ollama, through its native
  ``/api/chat`` route with tools and images (local by default).
* ``OpenAIProvider``: any OpenAI-compatible ``/chat/completions`` endpoint
  (vLLM, LM Studio, llama.cpp ``llama-server``, or an online service).

Ollama and OpenAI-compatible servers are reached with ``urllib``: no new
dependency. Every provider takes the same neutral history (see ``Call``,
``Outcome`` and ``Assistant``) and returns a ``Reply``.

Selection (``select_provider``), from environment variables:

* ``SYNCSCREEN_AI_PROVIDER``: ``auto`` (default), ``ollama``, ``openai``,
  ``anthropic`` or ``off``. ``auto`` is local only: it takes a model served by
  Ollama on this PC (or at ``SYNCSCREEN_AI_URL``) that can call tools. An online
  model is never chosen by itself: it must be asked for on purpose
  (``anthropic``, or ``openai`` with an online URL).
* ``SYNCSCREEN_AI_MODEL``: model name for the chosen provider (in ``auto``
  mode, the Ollama model).
* ``SYNCSCREEN_AI_URL``: server address (Ollama, or the OpenAI-compatible
  base URL ending in ``/v1``). Ollama also honours ``OLLAMA_HOST``.
* ``SYNCSCREEN_AI_KEY``: key for an OpenAI-compatible service (or ``OPENAI_API_KEY``).
* ``SYNCSCREEN_AI_VISION``: ``1`` or ``0`` to force image support on or off.
* ``SYNCSCREEN_AI_THINK``: ``1`` or ``0``: let an Ollama model think before
  answering (slower, sometimes more reliable). Default: off when the model allows it.
* ``SYNCSCREEN_AI_EFFORT``: Claude effort (default ``low``).
* ``SYNCSCREEN_AI_CONTEXT``: Ollama context size in tokens (default 8192).
* ``SYNCSCREEN_AI_KEEP_ALIVE``: how long Ollama keeps the model loaded (e.g. ``5m``, ``0``).
* ``SYNCSCREEN_AI_TIMEOUT``: seconds for one model answer (default 300).
"""
from __future__ import annotations

import base64
import ipaddress
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

ANTHROPIC_MODEL = "claude-opus-5-5"
OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_TIMEOUT = 300.0
DETECT_TIMEOUT = 1.5

# Ollama models tried in this order when SYNCSCREEN_AI_MODEL is not set: the
# strongest first. Only installed models are considered. See docs/fr/ia-agentique.md.
PREFERRED_OLLAMA_MODELS = [
    "qwen4:35b-a3b", "qwen3.8:27b", "qwen3.5:27b", "qwen3.5:35b", "gemma4:26b", "gemma4:31b",
    "qwen3.5:9b", "qwen3.5:latest", "mimo-v2.6:9b", "ministral-3:14b", "gemma4:12b", "ministral-3:8b",
    "gemma4:e4b", "qwen3.5:4b", "ministral-3:3b", "gpt-oss:20b", "qwen3.5:2b", "gemma4:e2b",
]


class AssistantUnavailable(RuntimeError):
    """No usable model: missing optional dependency, credentials or local server."""


class ProviderUnavailable(AssistantUnavailable):
    """The provider cannot be reached or is not configured."""


class ProviderError(RuntimeError):
    """The provider answered with an error."""


class ModelMissing(AssistantUnavailable):
    """The model asked for by name is not installed."""


@dataclass
class Call:
    """One tool call asked by the model."""

    id: str
    name: str
    arguments: dict[str, Any]
    error: str | None = None  # set when the arguments could not be read


@dataclass
class Outcome:
    """The result of one tool call, sent back to the model."""

    call_id: str
    name: str
    text: str
    image: bytes | None = None
    is_error: bool = False


@dataclass
class Reply:
    text: str
    calls: list[Call] = field(default_factory=list)
    stop: str = "end_turn"  # end_turn, tool_use, refusal, max_tokens, pause_turn
    raw: Any = None


# --- small HTTP helper -------------------------------------------------------------------


def is_local_url(url: str) -> bool:
    """True for loopback and private addresses (the model stays on this PC or the LAN)."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host in ("localhost",) or host.endswith(".localhost") or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def on_this_pc(url: str) -> bool:
    """True when the server runs on this PC (its graphics card is the one measured here)."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def http_json(method: str, url: str, payload: Any = None, headers: Mapping[str, str] | None = None,
              timeout: float = DEFAULT_TIMEOUT) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "application/json",
                                              **(headers or {})})
    # Local servers are reached directly, never through a system proxy.
    handlers = [urllib.request.ProxyHandler({})] if is_local_url(url) else []
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:600].decode("utf-8", "replace")
        try:
            message = json.loads(detail).get("error", detail)
            if isinstance(message, dict):
                message = message.get("message", detail)
        except (ValueError, AttributeError):
            message = detail
        raise ProviderError(f"{urllib.parse.urlsplit(url).netloc} answered {exc.code}: {message}".strip()) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ProviderUnavailable(f"{urllib.parse.urlsplit(url).netloc} is unreachable ({reason})") from exc
    try:
        return json.loads(body or b"{}")
    except ValueError as exc:
        raise ProviderError(f"{urllib.parse.urlsplit(url).netloc} sent an invalid answer") from exc


def _b64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode("ascii")


def _flag(value: str | None) -> bool | None:
    if value is None or value.strip() == "":
        return None
    return value.strip().lower() in ("1", "true", "yes", "on", "oui")


def _number(value: str | None, default: float) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


def _parse_arguments(raw: Any) -> tuple[dict[str, Any], str | None]:
    if raw is None or raw == "":
        return {}, None
    if isinstance(raw, dict):
        return raw, None
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except ValueError:
            return {}, f"The arguments are not valid JSON: {raw[:200]}"
        if isinstance(value, dict):
            return value, None
    return {}, "The arguments must be a JSON object"


# --- providers ---------------------------------------------------------------------------


class Provider:
    name = "none"
    model = ""
    url: str | None = None
    local = False
    vision = False

    def chat(self, system: str, history: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        return {"provider": self.name, "model": self.model, "url": self.url, "local": self.local,
                "vision": self.vision, "privacy": "local" if self.local else "online"}


class AnthropicProvider(Provider):
    """Claude, online. Screen images leave the network when the model looks at a screen."""

    name = "anthropic"
    local = False
    vision = True

    def __init__(self, model: str = ANTHROPIC_MODEL, effort: str = "low", client_factory: Any = None,
                 max_tokens: int = 16000):
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._client_factory = client_factory
        self._client: Any = None

    def client(self) -> Any:
        if self._client is None:
            if self._client_factory is not None:
                self._client = self._client_factory()
            else:
                try:
                    import anthropic
                except ImportError as exc:
                    raise ProviderUnavailable(
                        'Claude needs the optional dependency: pip install "syncscreen[ai]"') from exc
                self._client = anthropic.Anthropic()
        return self._client

    @staticmethod
    def _messages(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        for turn in history:
            role = turn["role"]
            if role == "user":
                messages.append({"role": "user", "content": turn["text"]})
            elif role == "assistant":
                raw = turn.get("raw")
                if isinstance(raw, tuple) and raw[0] == "anthropic":
                    # Replayed unchanged: thinking blocks must go back as they came.
                    messages.append({"role": "assistant", "content": raw[1]})
                    continue
                blocks: list[dict[str, Any]] = [{"type": "text", "text": turn["text"]}] if turn.get("text") else []
                blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                           for c in turn.get("calls") or []]
                messages.append({"role": "assistant", "content": blocks or turn.get("text") or "(no answer)"})
            elif role == "tool":
                results = []
                for out in turn["results"]:
                    content: Any = out.text
                    if out.image:
                        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                                "data": _b64(out.image)}},
                                   {"type": "text", "text": out.text}]
                    block = {"type": "tool_result", "tool_use_id": out.call_id, "content": content}
                    if out.is_error:
                        block["is_error"] = True
                    results.append(block)
                # All results of one turn go back in a single user message.
                messages.append({"role": "user", "content": results})
        return messages

    def chat(self, system: str, history: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        response = self.client().beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            tools=tools,
            messages=self._messages(history),
            output_config={"effort": self.effort},
            # If the model declines a request, the API retries it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        content = list(response.content or [])
        calls = []
        for block in content:
            if getattr(block, "type", None) == "tool_use":
                args = block.input if isinstance(block.input, dict) else {}
                calls.append(Call(block.id, block.name, args))
        text = "\n".join(b.text for b in content if getattr(b, "type", None) == "text" and b.text).strip()
        stop = response.stop_reason if response.stop_reason in (
            "tool_use", "refusal", "max_tokens", "pause_turn") else "end_turn"
        return Reply(text, calls, stop, raw=("anthropic", content))


class OllamaProvider(Provider):
    """A model served by Ollama (``/api/chat``). Local unless the model is an
    Ollama cloud model or the server is on another network."""

    name = "ollama"

    def __init__(self, model: str, url: str = OLLAMA_URL, vision: bool = True, think: bool | None = None,
                 timeout: float = DEFAULT_TIMEOUT, num_ctx: int = 8192, keep_alive: str | None = None,
                 remote: bool = False):
        self.model = model
        self.url = url.rstrip("/")
        self.vision = vision
        self.think = think
        self.timeout = timeout
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive
        self.local = is_local_url(self.url) and not remote
        self._ids = 0
        self.stats: list[dict[str, Any]] = []  # tokens and timings of each answer (bounded)

    def _messages(self, system: str, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for turn in history:
            role = turn["role"]
            if role == "user":
                messages.append({"role": "user", "content": turn["text"]})
            elif role == "assistant":
                message: dict[str, Any] = {"role": "assistant", "content": turn.get("text") or ""}
                if turn.get("calls"):
                    message["tool_calls"] = [{"function": {"name": c.name, "arguments": c.arguments}}
                                             for c in turn["calls"]]
                messages.append(message)
            elif role == "tool":
                images = []
                for out in turn["results"]:
                    messages.append({"role": "tool", "tool_name": out.name, "content": out.text})
                    if out.image and self.vision:
                        images.append(out)
                if images:
                    # Images go in a user message right after the results: every chat
                    # template accepts them there.
                    messages.append({"role": "user",
                                     "content": "(Automatic message) " + " ".join(o.text for o in images),
                                     "images": [_b64(o.image) for o in images if o.image]})
        return messages

    def chat(self, system: str, history: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(system, history),
            "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                         "parameters": t["input_schema"]}} for t in tools],
            "stream": False,
            "options": {"num_ctx": self.num_ctx},
        }
        if self.think is not None:
            payload["think"] = self.think
        if self.keep_alive is not None:
            payload["keep_alive"] = self.keep_alive
        try:
            data = http_json("POST", f"{self.url}/api/chat", payload, timeout=self.timeout)
        except ProviderError as exc:
            if "not found" in str(exc).lower():
                raise ProviderError(f"{exc}. Download it first: ollama pull {self.model}") from exc
            raise
        self._record(data)
        message = data.get("message") or {}
        calls = []
        for item in message.get("tool_calls") or []:
            function = item.get("function") or {}
            args, error = _parse_arguments(function.get("arguments"))
            self._ids += 1
            calls.append(Call(str(item.get("id") or f"call_{self._ids}"), str(function.get("name") or ""),
                              args, error))
        stop = "tool_use" if calls else ("max_tokens" if data.get("done_reason") == "length" else "end_turn")
        return Reply(str(message.get("content") or "").strip(), calls, stop)


    def _record(self, data: Mapping[str, Any]) -> None:
        eval_ns = data.get("eval_duration") or 0
        prompt_ns = data.get("prompt_eval_duration") or 0
        self.stats.append({
            "prompt_tokens": data.get("prompt_eval_count") or 0, "output_tokens": data.get("eval_count") or 0,
            "prompt_seconds": prompt_ns / 1e9, "output_seconds": eval_ns / 1e9,
            "load_seconds": (data.get("load_duration") or 0) / 1e9,
            "total_seconds": (data.get("total_duration") or 0) / 1e9})
        del self.stats[:-200]


class OpenAIProvider(Provider):
    """Any OpenAI-compatible ``/chat/completions`` endpoint."""

    name = "openai"

    def __init__(self, model: str, url: str, api_key: str | None = None, vision: bool = False,
                 timeout: float = DEFAULT_TIMEOUT):
        self.model = model
        self.url = url.rstrip("/")
        self.api_key = api_key
        self.vision = vision
        self.timeout = timeout
        self.local = is_local_url(self.url)

    def _messages(self, system: str, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for turn in history:
            role = turn["role"]
            if role == "user":
                messages.append({"role": "user", "content": turn["text"]})
            elif role == "assistant":
                message: dict[str, Any] = {"role": "assistant", "content": turn.get("text") or ""}
                if turn.get("calls"):
                    message["tool_calls"] = [{"id": c.id, "type": "function",
                                              "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                                             for c in turn["calls"]]
                messages.append(message)
            elif role == "tool":
                images = []
                for out in turn["results"]:
                    messages.append({"role": "tool", "tool_call_id": out.call_id, "content": out.text})
                    if out.image and self.vision:
                        images.append(out)
                if images:
                    parts: list[dict[str, Any]] = [
                        {"type": "text", "text": "(Automatic message) " + " ".join(o.text for o in images)}]
                    parts += [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64(o.image)}"}}
                              for o in images if o.image]
                    messages.append({"role": "user", "content": parts})
        return messages

    def chat(self, system: str, history: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        payload = {
            "model": self.model,
            "messages": self._messages(system, history),
            "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                         "parameters": t["input_schema"]}} for t in tools],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        data = http_json("POST", f"{self.url}/chat/completions", payload, headers, timeout=self.timeout)
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(f"{self.model} sent no answer")
        choice = choices[0]
        message = choice.get("message") or {}
        if message.get("refusal") or choice.get("finish_reason") == "content_filter":
            return Reply(str(message.get("refusal") or ""), [], "refusal")
        calls = []
        for n, item in enumerate(message.get("tool_calls") or [], start=1):
            function = item.get("function") or {}
            args, error = _parse_arguments(function.get("arguments"))
            calls.append(Call(str(item.get("id") or f"call_{n}"), str(function.get("name") or ""), args, error))
        finish = choice.get("finish_reason")
        stop = "tool_use" if calls else ("max_tokens" if finish == "length" else "end_turn")
        return Reply(str(message.get("content") or "").strip(), calls, stop)


# --- selection ---------------------------------------------------------------------------


def ollama_url(env: Mapping[str, str]) -> str:
    raw = (env.get("SYNCSCREEN_AI_URL") or env.get("OLLAMA_HOST") or OLLAMA_URL).strip()
    if "://" not in raw:
        raw = "http://" + raw
    parts = urllib.parse.urlsplit(raw)
    host = parts.hostname or "127.0.0.1"
    if host in ("0.0.0.0", "::"):  # a listening address, reached through loopback
        host = "127.0.0.1"
    port = parts.port or 11434
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{host}:{port}"


def ollama_models(url: str, timeout: float = DETECT_TIMEOUT) -> list[dict[str, Any]]:
    """Installed models (``/api/tags``). Raises ProviderUnavailable if Ollama does not answer."""
    data = http_json("GET", f"{url}/api/tags", timeout=timeout)
    return [m for m in data.get("models") or [] if isinstance(m, dict) and m.get("name")]


def ollama_capabilities(url: str, model: str, timeout: float = DETECT_TIMEOUT * 2) -> set[str]:
    """Capabilities of one model (``/api/show``): completion, tools, vision, thinking..."""
    try:
        data = http_json("POST", f"{url}/api/show", {"model": model}, timeout=timeout)
    except ProviderError:
        return set()
    return {str(c).lower() for c in data.get("capabilities") or []}


def _is_remote_model(entry: Mapping[str, Any]) -> bool:
    name = str(entry.get("name", "")).lower()
    return bool(entry.get("remote_host") or entry.get("remote_model")) or name.endswith(("-cloud", ":cloud"))


def choose_ollama_model(url: str, wanted: str | None = None, timeout: float = DETECT_TIMEOUT,
                        too_big: Callable[[str], bool] | None = None) -> tuple[dict[str, Any], set[str]] | None:
    """The model to use among the installed ones: ``wanted`` if given, else the
    first of PREFERRED_OLLAMA_MODELS that is installed, else any model that can
    call tools. Cloud models are only taken when asked for by name.
    ``too_big(name)``: among the preferred models, those too large for this
    PC's graphics card come after the ones that fit."""
    models = ollama_models(url, timeout)
    by_name = {m["name"]: m for m in models}
    if wanted:
        entry = by_name.get(wanted) or by_name.get(f"{wanted}:latest")
        if entry is None:
            raise ModelMissing(f"The Ollama model '{wanted}' is not installed: ollama pull {wanted}")
        return entry, ollama_capabilities(url, entry["name"])
    local = [m for m in models if not _is_remote_model(m)]
    ordered: list[dict[str, Any]] = []
    for candidate in PREFERRED_OLLAMA_MODELS:
        ordered += [m for m in local if (m["name"] == candidate or m["name"].startswith(candidate + "-"))
                    and m not in ordered]
    if too_big is not None:  # a known model that fits beats a stronger one that does not
        ordered = [m for m in ordered if not too_big(m["name"])] + [m for m in ordered if too_big(m["name"])]
    ordered += [m for m in local if m not in ordered]
    for entry in ordered[:12]:
        caps = ollama_capabilities(url, entry["name"])
        if "tools" in caps:
            return entry, caps
    return None


def _ollama_provider(env: Mapping[str, str], wanted: str | None) -> OllamaProvider | None:
    url = ollama_url(env)
    too_big = None
    if on_this_pc(url):
        from syncscreen.ai import setup  # it imports this module

        too_big = setup.too_big_here
    found = choose_ollama_model(url, wanted, too_big=too_big)
    if found is None:
        return None
    entry, caps = found
    vision = _flag(env.get("SYNCSCREEN_AI_VISION"))
    think = _flag(env.get("SYNCSCREEN_AI_THINK"))
    if think is None and "thinking" in caps:
        think = False  # short commands: answer at once
    return OllamaProvider(entry["name"], url, vision=("vision" in caps) if vision is None else vision,
                          think=think, timeout=_number(env.get("SYNCSCREEN_AI_TIMEOUT"), DEFAULT_TIMEOUT),
                          num_ctx=int(_number(env.get("SYNCSCREEN_AI_CONTEXT"), 8192)),
                          keep_alive=env.get("SYNCSCREEN_AI_KEEP_ALIVE") or None, remote=_is_remote_model(entry))


def _anthropic_provider(env: Mapping[str, str], model: str | None) -> AnthropicProvider:
    return AnthropicProvider(model or env.get("SYNCSCREEN_ANTHROPIC_MODEL") or ANTHROPIC_MODEL,
                             effort=env.get("SYNCSCREEN_AI_EFFORT") or "low")


NO_MODEL = ("No local AI model is available. Click Install local AI in the Assistant panel, or install "
            "Ollama (https://ollama.com) and download a model that can call tools: `ollama pull qwen3.5:4b` "
            "(graphics card of 5 to 10 GB), `ollama pull qwen3.5:9b` (10 GB or more) or `ollama pull qwen3.5:2b` "
            "(no graphics card). Simple commands (start, stop, show, marker) work without a model. "
            "An online model is only used when chosen on purpose: SYNCSCREEN_AI_PROVIDER=anthropic.")


def select_provider(env: Mapping[str, str] | None = None) -> Provider:
    """The provider chosen by the environment (see the module docstring)."""
    env = os.environ if env is None else env
    choice = (env.get("SYNCSCREEN_AI_PROVIDER") or "auto").strip().lower()
    model = (env.get("SYNCSCREEN_AI_MODEL") or "").strip() or None
    if choice in ("off", "none", "disabled"):
        raise ProviderUnavailable("The assistant is turned off (SYNCSCREEN_AI_PROVIDER=off)")
    if choice == "ollama":
        provider = _ollama_provider(env, model)
        if provider is None:
            raise ProviderUnavailable("Ollama has no model that can call tools: ollama pull qwen3.5:4b")
        return provider
    if choice in ("anthropic", "claude"):
        return _anthropic_provider(env, model)
    if choice in ("openai", "openai-compatible", "vllm", "lmstudio", "llama.cpp", "llamacpp"):
        url = (env.get("SYNCSCREEN_AI_URL") or "").strip()
        if not url or not model:
            raise ProviderUnavailable("An OpenAI-compatible server needs SYNCSCREEN_AI_URL "
                                      "(e.g. http://127.0.0.1:1234/v1) and SYNCSCREEN_AI_MODEL")
        return OpenAIProvider(model, url, env.get("SYNCSCREEN_AI_KEY") or env.get("OPENAI_API_KEY") or None,
                              vision=bool(_flag(env.get("SYNCSCREEN_AI_VISION"))),
                              timeout=_number(env.get("SYNCSCREEN_AI_TIMEOUT"), DEFAULT_TIMEOUT))
    if choice != "auto":
        raise ProviderUnavailable(f"Unknown SYNCSCREEN_AI_PROVIDER '{choice}': use auto, ollama, anthropic or openai")
    # auto: local only. Nothing leaves the network unless an online model was chosen on purpose.
    try:
        provider = _ollama_provider(env, model)
    except ProviderUnavailable as exc:
        log.debug("Ollama not reachable: %s", exc)
        raise ProviderUnavailable(NO_MODEL) from exc
    except ProviderError as exc:
        raise ProviderUnavailable(f"Ollama answered with an error ({exc}). {NO_MODEL}") from exc
    if provider is None:
        raise ProviderUnavailable("Ollama runs but has no model that can call tools. " + NO_MODEL)
    return provider
