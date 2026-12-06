"""Natural-language assistant that drives SyncScreen with tools.

Local first. Three layers answer a message, in this order:

1. A pending confirmation: "oui" / "non" after "Confirmer l'arrêt ?".
2. The fast path (``syncscreen.ai.fastpath``): common commands understood in
   code, in a few milliseconds, even with no model installed
   (``SYNCSCREEN_AI_FAST_PATH=0`` sends everything to the model).
3. A language model with tools (``syncscreen.ai.tools``). By default a local
   model served by Ollama: nothing leaves the local network. An online model
   (Claude, or an OpenAI-compatible service) is only used when chosen on
   purpose with ``SYNCSCREEN_AI_PROVIDER`` (see ``syncscreen.ai.providers``).

Stopping the recording and removing a station always wait for the user's
"yes", whoever asked for them (fast path or model).

``Assistant.ask`` returns ``{"reply", "actions", "stop_reason", "handled_by"}``
and, when a confirmation is needed, ``"confirm": {"tool", "question"}``. Each
action is ``{"tool", "ok", "summary"}`` for the interface.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Mapping
from typing import Any

from syncscreen import errors
from syncscreen.ai import fastpath, voice
from syncscreen.ai.providers import (
    ANTHROPIC_MODEL,
    AssistantUnavailable,
    Call,
    Outcome,
    Provider,
    ProviderUnavailable,
    select_provider,
)
from syncscreen.ai.tools import (
    NEEDS_CONFIRMATION,
    PREVIEW_WIDTH,
    Toolbox,
    check_args,
    now_text,
    resolve_source,
    resolve_station,
    station_name,
)

__all__ = ["ANTHROPIC_MODEL", "MAX_STEPS", "Assistant", "AssistantUnavailable", "resolve_source",
           "resolve_station", "system_prompt", "with_time"]

log = logging.getLogger(__name__)

MAX_STEPS = 8
MAX_HISTORY_TURNS = 40
MAX_MESSAGE = 4000
RETRY_DETECTION_AFTER = 15.0

SYSTEM_PROMPT = """You are the assistant of a SyncScreen control room. SyncScreen records the screens of \
several computers ("stations") of a local network at full quality, on a common clock. A station can have \
several screens. One screen of one station is a "source" (id "<station id>#<screen index>"). One source at \
a time is "shown" in the final video; switching changes which one. Every source keeps its full recording, \
so a switch can be corrected later.

How to work:
- Act through the tools, with as few calls as possible. Names are resolved by SyncScreen: pass stations \
as the user said them ("2", "PC-SIM", "this PC", "le PC du simulateur") and screens as indexes.
- Call get_state only when a station or a screen is unclear, or to answer a question about the state.
- Only start a recording when the user asks for it. If starting fails because a station is unreachable, \
say so and offer to start without it.
- stop_recording and remove_station are confirmed by SyncScreen itself: call them as soon as the user \
asks, then stop; SyncScreen asks the user.
- Planned recordings use the local time. Turn relative dates ("tomorrow at 9") into ISO dates with the \
current local time given after the user's message. If the start or the duration is missing, ask for it \
instead of guessing.
- If a tool returns an error, fix the call once with the hint given, or explain the problem.
- Never claim an action that a tool did not confirm.
- Answer in the user's language, in one or two short sentences, and say what you did."""

VISION_NOTE = "- Use look_at_screen only when you need to see what a screen shows; it sends an image of it."
NO_VISION_NOTE = "- This model cannot see images: do not use look_at_screen to describe a screen."
WAITING = ("Not done yet: SyncScreen asked the user to confirm. Do not call it again; the user answers "
           "SyncScreen directly.")


def system_prompt(vision: bool) -> str:
    """Stable text: a local server keeps it, with the tools, in its prompt cache."""
    return f"{SYSTEM_PROMPT}\n{VISION_NOTE if vision else NO_VISION_NOTE}"


def with_time(text: str, now: str | None = None) -> str:
    """The user's message with the local time, for relative dates ("demain à 9 h").
    The time goes with each message and not in the system prompt, so that the
    system prompt and the tools stay identical and are not read again."""
    return f"{text}\n\n(Current local time: {now or now_text()}.)"


class Assistant:
    """One conversation that can act on the control room."""

    def __init__(self, room: Any, scheduler: Any = None, provider: Provider | None = None, *,
                 env: Mapping[str, str] | None = None, preview_width: int = PREVIEW_WIDTH,
                 fast_path: bool | None = None):
        self.toolbox = Toolbox(room, scheduler, preview_width)
        self._env = env
        self._provider = provider
        self._provider_error: str | None = None
        self._checked_at = 0.0
        self._provider_lock = threading.Lock()
        self._history: list[dict[str, Any]] = []
        self._pending: dict[str, Any] | None = None
        self._unavailable: list[str] = []  # stations that could not start, for "start without it"
        self._lock = threading.Lock()
        if fast_path is None:
            fast_path = (os.environ if env is None else env).get("SYNCSCREEN_AI_FAST_PATH", "1") != "0"
        self.fast_path = fast_path

    @property
    def room(self) -> Any:
        return self.toolbox.room

    @property
    def scheduler(self) -> Any:
        return self.toolbox.scheduler

    # --- provider -------------------------------------------------------------------

    def provider(self) -> Provider:
        """The model provider, chosen at first use. A failed detection is retried
        after a few seconds, so starting Ollama later is enough."""
        with self._provider_lock:
            if self._provider is not None:
                return self._provider
            if self._provider_error and time.monotonic() - self._checked_at < RETRY_DETECTION_AFTER:
                raise ProviderUnavailable(self._provider_error)
            self._checked_at = time.monotonic()
            try:
                self._provider = select_provider(self._env)
            except AssistantUnavailable as exc:
                self._provider_error = str(exc)
                raise
            self._provider_error = None
            log.info("Assistant model: %s", self._provider.describe())
            return self._provider

    def redetect(self) -> None:
        """Choose the model again (a model was just installed)."""
        with self._provider_lock:
            if self._provider is None or not getattr(self._provider, "remote", False):
                self._provider, self._provider_error, self._checked_at = None, None, 0.0

    def status(self) -> dict[str, Any]:
        """Which model answers, where it runs and what it can do, for the interface."""
        try:
            info: dict[str, Any] = {"available": True, "error": None, **self.provider().describe()}
        except AssistantUnavailable as exc:
            info = {"available": False, "error": str(exc), "provider": None, "model": None, "url": None,
                    "local": None, "vision": None, "privacy": None}
        info["fast_path"] = self.fast_path
        info["pending_confirmation"] = (
            {"tool": self._pending["tool"], "question": self._pending["question"]} if self._pending else None)
        info["tools"] = [t["name"] for t in self.toolbox.specs()]
        info["voice"] = voice.status(self._env)
        return info

    # --- tools for other agents (MCP server, LangChain) ---------------------------------

    def tool_specs(self) -> list[dict[str, Any]]:
        return self.toolbox.specs()

    def call_tool(self, name: str, arguments: Any = None) -> dict[str, Any]:
        """Run one tool for an external agent. Never raises; see ``ToolResult.to_json``.
        External agents (Claude Code, LangChain) confirm actions on their own side."""
        return self.toolbox.call_json(str(name or ""), arguments, vision=True)

    # --- conversation -------------------------------------------------------------

    def reset(self) -> None:
        with self._lock:
            self._history = []
            self._pending = None
            self._unavailable = []

    def confirm(self, answer: bool, language: str | None = None) -> dict[str, Any]:
        """Answer the pending confirmation (for "Yes" / "No" buttons)."""
        lang = language or "fr"
        return self.ask(("oui" if lang == "fr" else "yes") if answer else ("non" if lang == "fr" else "no"), lang)

    def ask(self, text: str, language: str | None = None) -> dict[str, Any]:
        """Answer one user message: confirmation, fast path, or the model with tools."""
        text = str(text or "").strip()[:MAX_MESSAGE]
        if not text:
            raise ValueError("Empty message")
        with self._lock:
            default = self._pending["lang"] if self._pending else "fr"
            lang = language.split("-")[0].lower() if language else fastpath.language(text, default)
            if self._pending is not None:
                answer = self._answer_pending(text, lang)
                if answer is not None:
                    return answer
            if self.fast_path:
                answer = self._fast(text, lang)
                if answer is not None:
                    return answer
            return self._with_model(text, lang)

    def ask_audio(self, audio: bytes, language: str | None = None) -> dict[str, Any]:
        """Transcribe a voice command on this PC, then ``ask`` it. Adds ``transcript``."""
        transcript = voice.transcribe(audio, language, env=self._env)
        if not transcript:
            return {"reply": "", "actions": [], "stop_reason": "no_speech", "handled_by": "voice",
                    "transcript": ""}
        answer = self.ask(transcript, language)
        answer["transcript"] = transcript
        return answer

    # --- layers ---------------------------------------------------------------------

    def _remember(self, text: str, reply: str) -> None:
        self._history = _trim(self._history + [{"role": "user", "text": text},
                                               {"role": "assistant", "text": reply, "calls": [], "raw": None}])

    def _needs_confirmation(self, tool: str) -> bool:
        """Stopping asks first only when something records: otherwise it changes nothing."""
        if tool not in NEEDS_CONFIRMATION:
            return False
        if tool != "stop_recording":
            return True
        state = self.room.state()
        session = state.get("session") or {}
        return session.get("state") in ("starting", "recording") or any(
            s.get("in_session") for s in state.get("stations") or [])

    def _ask_confirmation(self, tool: str, args: dict[str, Any], lang: str) -> dict[str, Any]:
        state = self.room.state()
        details = dict(args)
        if tool == "remove_station":
            details["name"] = station_name(state, resolve_station(state, args["station"]))
        question = fastpath.question(tool, details, state, lang)
        self._pending = {"tool": tool, "args": args, "details": details, "question": question, "lang": lang}
        return {"tool": tool, "question": question}

    def _answer_pending(self, text: str, lang: str) -> dict[str, Any] | None:
        pending, self._pending = self._pending, None
        decision = fastpath.yes_or_no(text)
        if decision is None:
            return None  # another request: the pending action is dropped
        if not decision:
            reply = fastpath.cancelled_text(lang)
            self._remember(text, reply)
            return {"reply": reply, "actions": [], "stop_reason": "cancelled", "handled_by": "confirmation"}
        reply, action = self._run_here(pending["tool"], pending["args"], pending["details"], lang)
        self._remember(text, reply)
        return {"reply": reply, "actions": [action], "stop_reason": "confirmed", "handled_by": "confirmation"}

    def _note(self, tool: str, exc: BaseException | None) -> None:
        """Remember which stations could not start, for "start without it"."""
        if tool == "start_recording":
            ids = getattr(exc, "ids", None) or getattr(getattr(exc, "__cause__", None), "ids", None)
            self._unavailable = list(ids or [])

    def _run_here(self, tool: str, args: dict[str, Any], details: dict[str, Any],
                  lang: str) -> tuple[str, dict[str, Any]]:
        """Run a tool for the fast path or a confirmation: the reply and the action."""
        try:
            result = self.toolbox.run(tool, args)
        except Exception as exc:  # noqa: BLE001 - shown to the user as is
            self._note(tool, exc)
            message = str(exc) or type(exc).__name__
            if self._unavailable and tool == "start_recording":
                state = self.room.state()
                reply = fastpath.unavailable_text([station_name(state, i) for i in self._unavailable], lang)
            else:
                reply = fastpath.error_text(message, lang)
            return reply, _failed(tool, message)
        self._note(tool, None)
        return (fastpath.done_text(tool, details, self.room.state(), lang),
                {"tool": tool, "ok": True, "summary": result.summary, "params": result.params})

    def _fast(self, text: str, lang: str) -> dict[str, Any] | None:
        try:
            intent = fastpath.match(text, self.room.state(), self._unavailable)
        except Exception:  # noqa: BLE001 - the fast path must never block the model
            log.exception("Fast path")
            return None
        if intent is None:
            return None
        if self._needs_confirmation(intent.tool):
            confirm = self._ask_confirmation(intent.tool, intent.args, lang)
            self._remember(text, confirm["question"])
            return {"reply": confirm["question"], "actions": [], "stop_reason": "confirm",
                    "handled_by": "fast_path", "confirm": confirm}
        reply, action = self._run_here(intent.tool, intent.args, intent.args, lang)
        self._remember(text, reply)
        return {"reply": reply, "actions": [action], "stop_reason": "fast_path", "handled_by": "fast_path"}

    def _with_model(self, text: str, lang: str) -> dict[str, Any]:
        provider = self.provider()
        tools = self.toolbox.specs()
        system = system_prompt(provider.vision)
        history = self._history + [{"role": "user", "text": with_time(text)}]
        actions: list[dict[str, Any]] = []
        reply = ""
        stop: str | None = None
        confirm: dict[str, Any] | None = None
        for _ in range(MAX_STEPS):
            result = provider.chat(system, history, tools)
            stop = result.stop
            history.append({"role": "assistant", "text": result.text, "calls": result.calls, "raw": result.raw})
            if stop == "refusal":
                reply = "The model declined this request."
                break
            if stop == "pause_turn":
                continue
            if result.text:
                reply = result.text
            if stop != "tool_use" or not result.calls:
                if result.calls:  # cut answer: its calls are not run, nor kept
                    history[-1] = {"role": "assistant", "text": result.text or "(cut answer)", "calls": [],
                                   "raw": None}
                break
            outcomes = []
            for call in result.calls:
                if confirm is not None:
                    outcomes.append(Outcome(call.id, call.name, "Not run: waiting for the user's confirmation.",
                                            is_error=True))
                    continue
                outcome, confirm = self._run(call, provider.vision, actions, lang)
                outcomes.append(outcome)
            history.append({"role": "tool", "results": outcomes})
            if confirm is not None:
                reply = confirm["question"]
                stop = "confirm"
                history.append({"role": "assistant", "text": reply, "calls": [], "raw": None})
                break
        else:
            reply = reply or "I stopped after too many steps."
            history.append({"role": "assistant", "text": reply, "calls": [], "raw": None})
        self._history = _trim(_drop_images(history))
        answer = {"reply": reply, "actions": actions, "stop_reason": stop, "handled_by": "model"}
        if confirm is not None:
            answer["confirm"] = confirm
        return answer

    def _run(self, call: Call, vision: bool, actions: list[dict[str, Any]],
             lang: str) -> tuple[Outcome, dict[str, Any] | None]:
        if call.error:
            actions.append(_failed(call.name, call.error))
            return Outcome(call.id, call.name, f"Error: {call.error}", is_error=True), None
        try:
            if self._needs_confirmation(call.name):
                args = check_args(self.toolbox.tool(call.name), call.arguments)
                confirm = self._ask_confirmation(call.name, args, lang)
                return Outcome(call.id, call.name, WAITING), confirm
            result = self.toolbox.run(call.name, call.arguments, vision=vision)
        except Exception as exc:  # noqa: BLE001 - the model sees the error and can react
            self._note(call.name, exc)
            message = str(exc) or type(exc).__name__
            actions.append(_failed(call.name, message))
            return Outcome(call.id, call.name, f"Error: {message}", is_error=True), None
        self._note(call.name, None)
        actions.append({"tool": call.name, "ok": True, "summary": result.summary, "params": result.params})
        return Outcome(call.id, call.name, result.text, result.image), None


def _failed(tool: str, message: str) -> dict[str, Any]:
    """A failed action, with the error's code so the page can translate it."""
    code, params = errors.classify(message)
    return {"tool": tool, "ok": False, "summary": message, "code": code, "params": params}


def _drop_images(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Screen images are only useful for the request that took them: keep the
    conversation light, especially for local models with a small context."""
    for turn in history:
        if turn["role"] == "tool":
            for out in turn["results"]:
                if out.image:
                    out.image = None
                    out.text += " (The image is no longer attached.)"
    return history


def _trim(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the conversation short, cutting only before a user message so that
    tool calls and their results stay together."""
    if len(history) <= MAX_HISTORY_TURNS:
        return history
    for start in range(len(history) - MAX_HISTORY_TURNS, len(history)):
        if history[start]["role"] == "user":
            return history[start:]
    return []
