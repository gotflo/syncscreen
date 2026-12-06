"""Feasibility check of the assistant: realistic commands in French and in
English, run on a demo control room. Nothing is recorded and no station is
contacted. With the default settings only local models are used (Ollama).

    python -m syncscreen.ai.evaluate                    fast path, then the local model if one is found
    python -m syncscreen.ai.evaluate --model qwen3.5:9b
    python -m syncscreen.ai.evaluate --no-fast-path     every command goes to the model
    python -m syncscreen.ai.evaluate --fast-path-only   no model at all
    python -m syncscreen.ai.evaluate --json             results as JSON

Each case checks the effect on the demo room (screens selected, recording
started, source shown, marker, planned recording), not the wording of the
answer. Latency is measured per message; for Ollama the token rates come from
the server's own counters.

``DemoRoom`` and ``DemoScheduler`` follow the contracts of ``ControlRoom`` and
of the scheduler; the tests use them too.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from syncscreen.ai.providers import AssistantUnavailable, Call, Provider, Reply, select_provider
from syncscreen.assistant import Assistant


def _demo_jpeg() -> bytes:
    """A real, small screen image: models refuse bytes that do not decode."""
    import cv2
    import numpy as np

    image = np.full((360, 640, 3), 40, np.uint8)
    image[180:, :] = (40, 90, 140)  # ground under a horizon line, as on a flight display
    cv2.putText(image, "ALT 3500  SPD 120", (40, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise RuntimeError("Could not encode the demo image")
    return data.tobytes()


JPEG = _demo_jpeg()


def _monitors(*sizes: tuple[int, int]) -> list[dict[str, Any]]:
    return [{"index": n, "width": w, "height": h, "primary": n == 1} for n, (w, h) in enumerate(sizes, start=1)]


def _card(station_id: str, name: str, monitors: list[dict[str, Any]], local: bool = False) -> dict[str, Any]:
    return {"id": station_id, "name": name, "address": None if local else station_id, "local": local,
            "here": local, "status": "ready", "error": None, "monitors": monitors, "selected": [1], "active": [],
            "in_session": False}


def small_layout() -> list[dict[str, Any]]:
    """This PC with two screens and one other station (used by the tests)."""
    return [_card("local", "STUDIO", _monitors((1920, 1080), (1280, 1024)), local=True),
            _card("10.0.0.2:5000", "PC-SIM", _monitors((2560, 1440)))]


def lab_layout() -> list[dict[str, Any]]:
    """A small lab: this PC (2 screens), a simulator PC (2 screens), an EEG PC (1 screen)."""
    return [_card("local", "STUDIO", _monitors((1920, 1080), (1280, 1024)), local=True),
            _card("10.0.0.2:5000", "PC-SIM", _monitors((2560, 1440), (1920, 1080))),
            _card("10.0.0.3:5000", "PC-EEG", _monitors((1920, 1080)))]


class StationsUnavailable(RuntimeError):
    """Same shape as ``control.StationsUnavailable``."""

    def __init__(self, message: str, ids: list[str]):
        super().__init__(message)
        self.ids = ids


class DemoRoom:
    """A control room in memory, with the methods the tools use. ``calls``
    keeps every call; ``unavailable`` lists stations that refuse to start."""

    def __init__(self, stations: list[dict[str, Any]] | None = None) -> None:
        self.stations = stations if stations is not None else small_layout()
        self.shown: str | None = None
        self.session: dict[str, Any] | None = None
        self.calls: list[tuple] = []
        self.unavailable: list[str] = []

    def _station(self, station_id: str) -> dict[str, Any]:
        for s in self.stations:
            if s["id"] == station_id:
                return s
        raise ValueError("Unknown station")

    def label(self, source: str) -> str:
        station_id, _, monitor = source.rpartition("#")
        s = self._station(station_id)
        return f"{s['name']} screen {monitor}" if len(s["monitors"]) > 1 else s["name"]

    def recording(self) -> bool:
        return bool(self.session) and self.session["state"] == "recording"

    def state(self) -> dict[str, Any]:
        sources = [{"id": f"{s['id']}#{m}", "station": s["id"], "monitor": m, "name": s["name"],
                    "label": self.label(f"{s['id']}#{m}"), "recording": s["in_session"] and m in s["active"]}
                   for s in self.stations for m in (s["active"] if s["in_session"] else s["selected"])]
        shown = self.shown if any(x["id"] == self.shown for x in sources) else (sources[0]["id"] if sources else None)
        return {"this_station": {"name": "STUDIO", "ip": "10.0.0.1", "port": 5000},
                "stations": copy.deepcopy(self.stations), "sources": sources, "shown": shown,
                "session": copy.deepcopy(self.session), "host": None, "notice": None}

    def _full(self, source: str) -> str:
        if "#" in source:
            return source
        station = self._station(source)
        return f"{source}#{(station['active'] if station['in_session'] else station['selected'])[0]}"

    def start(self, shown: str | None = None, exclude: list[str] | None = None) -> dict[str, Any]:
        self.calls.append(("start", shown, exclude))
        missing = [i for i in self.unavailable if i not in (exclude or [])]
        if missing:
            raise StationsUnavailable("Some stations cannot record", missing)
        if self.recording():
            raise RuntimeError("A recording is already in progress")
        self.session = {"name": "2026-12-06_10-00-00", "state": "recording", "duration": 0.0,
                        "switches": [], "markers": []}
        for s in self.stations:
            if s["id"] not in (exclude or []) and s["selected"]:
                s["active"], s["in_session"] = list(s["selected"]), True
        if shown:
            self.shown = self._full(shown)
        return self.state()

    def stop(self) -> dict[str, Any]:
        self.calls.append(("stop",))
        if not self.session:
            raise RuntimeError("No recording in progress")
        self.session["state"] = "assembling"
        for s in self.stations:
            s["in_session"] = False
        return self.state()

    def switch(self, source: str) -> dict[str, Any]:
        self.calls.append(("switch", source))
        target = self._full(source)
        if self.recording() and target not in [x["id"] for x in self.state()["sources"]]:
            raise ValueError(f"{self.label(target)} is not being recorded: include this screen first")
        self.shown = target
        return self.state()

    def set_monitors(self, station_id: str, monitors: list[int]) -> dict[str, Any]:
        self.calls.append(("set_monitors", station_id, list(monitors)))
        station = self._station(station_id)
        wanted = sorted({int(m) for m in monitors})
        unknown = [m for m in wanted if m not in [x["index"] for x in station["monitors"]]]
        if unknown:
            raise ValueError(f"Unknown screen {unknown} on {station['name']}")
        station["selected"] = wanted
        if self.recording():
            station["active"], station["in_session"] = list(wanted), bool(wanted)
        return self.state()

    def mark(self, label: str, source: str = "control room") -> dict[str, Any]:
        self.calls.append(("mark", label, source))
        if not self.recording():
            raise RuntimeError("Markers need a recording in progress")
        self.session["markers"].append({"label": label})
        return self.state()

    def add(self, address: str) -> dict[str, Any]:
        self.calls.append(("add", address))
        return {"id": f"{address}:5000", "name": "NEW-PC"}

    def remove(self, station_id: str) -> None:
        self.calls.append(("remove", station_id))
        if station_id == "local":
            raise ValueError("Unknown station")
        self.stations = [s for s in self.stations if s["id"] != station_id]

    def preview(self, station_id: str, width: int = 640, monitor: int | None = None) -> bytes:
        self.calls.append(("preview", station_id, width, monitor))
        return JPEG

    def validate(self, count: int = 5, interval: float = 1.5) -> dict[str, Any]:
        self.calls.append(("validate", count, interval))
        if not self.recording():
            raise RuntimeError("The synchronization test runs during a recording")
        return self.state()


class DemoScheduler:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.added: list[dict[str, Any]] = []
        self._next = 1

    def add(self, entry: dict[str, Any]) -> dict[str, Any]:
        self.added.append(copy.deepcopy(entry))
        stored = {**entry, "id": f"s{self._next}", "next_start": entry["start"]}
        self._next += 1
        self.entries.append(stored)
        return stored

    def list(self) -> list[dict[str, Any]]:
        return list(self.entries)

    def remove(self, entry_id: str) -> None:
        before = len(self.entries)
        self.entries = [e for e in self.entries if e["id"] != entry_id]
        if len(self.entries) == before:
            raise KeyError(entry_id)

    def next_runs(self, limit: int = 5) -> list[dict[str, Any]]:
        return [{"id": e["id"], "name": e["name"], "start": e["next_start"]} for e in self.entries][:limit]


# --- the cases ----------------------------------------------------------------------------

SIM, EEG = "10.0.0.2:5000", "10.0.0.3:5000"
Check = Callable[[DemoRoom, DemoScheduler, list[dict[str, Any]]], str | None]


@dataclass
class Case:
    """One realistic request. ``texts`` are the user's messages in order;
    ``check`` returns None when the effect is right, or the reason. ``reference``
    gives, per message sent to a model, the tool calls of a correct answer
    (one list per step): it proves the case can be passed."""

    id: str
    lang: str
    texts: list[str]
    check: Check
    setup: str = "idle"
    reference: dict[str, list[list[tuple[str, dict[str, Any]]]]] = field(default_factory=dict)


def _tomorrow() -> str:
    return (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")


def _station(room: DemoRoom, name: str) -> dict[str, Any]:
    return next(s for s in room.stations if s["name"] == name)


def _kinds(room: DemoRoom) -> list[str]:
    return [c[0] for c in room.calls if c[0] != "preview"]


def _all(*checks: Check) -> Check:
    def run(room: DemoRoom, sched: DemoScheduler, answers: list[dict[str, Any]]) -> str | None:
        for check in checks:
            reason = check(room, sched, answers)
            if reason:
                return reason
        return None
    return run


def recording(expected: bool = True) -> Check:
    def run(room, sched, answers):
        if room.recording() != expected:
            return "recording should be " + ("on" if expected else "off")
        return None
    return run


def selected(name: str, screens: list[int]) -> Check:
    def run(room, sched, answers):
        got = _station(room, name)["selected"]
        return None if got == screens else f"{name}: screens {got}, expected {screens}"
    return run


def shown(source: str) -> Check:
    def run(room, sched, answers):
        got = room.state()["shown"]
        return None if got == source else f"shown {got}, expected {source}"
    return run


def excluded(station_id: str) -> Check:
    def run(room, sched, answers):
        starts = [c for c in room.calls if c[0] == "start"]
        if not starts or station_id not in (starts[-1][2] or []):
            return f"{station_id} should be left out of the recording"
        return None
    return run


def marker(*words: str) -> Check:
    def run(room, sched, answers):
        labels = [m["label"].lower() for m in (room.session or {}).get("markers", [])]
        if not any(all(w in label for w in words) for label in labels):
            return f"no marker with {words}: {labels}"
        return None
    return run


def called(kind: str, *args: Any) -> Check:
    def run(room, sched, answers):
        if any(c[0] == kind and c[1:1 + len(args)] == args for c in room.calls):
            return None
        return f"{kind}{args} was not called"
    return run


def not_called(*kinds: str) -> Check:
    def run(room, sched, answers):
        found = [k for k in _kinds(room) if k in kinds]
        return f"unexpected {found}" if found else None
    return run


def only(*kinds: str) -> Check:
    def run(room, sched, answers):
        extra = [k for k in _kinds(room) if k not in kinds]
        return f"unexpected actions {extra}" if extra else None
    return run


def used_tool(tool: str) -> Check:
    def run(room, sched, answers):
        done = [a["tool"] for answer in answers for a in answer.get("actions", []) if a.get("ok")]
        return None if tool in done else f"{tool} was not used ({done})"
    return run


def replied(*words: str) -> Check:
    def run(room, sched, answers):
        text = (answers[-1].get("reply") or "").lower() if answers else ""
        return None if all(w.lower() in text for w in words) else f"the answer does not mention {words}"
    return run


def planned(time_of_day: str, seconds: int, repeat: dict[str, Any]) -> Check:
    def run(room, sched, answers):
        if len(sched.added) != 1:
            return f"{len(sched.added)} planned recording(s), expected 1"
        entry = sched.added[0]
        problems = []
        if entry.get("start") != f"{_tomorrow()}T{time_of_day}":
            problems.append(f"start {entry.get('start')}")
        duration = entry.get("duration")
        if duration is None and entry.get("end"):
            duration = (datetime.fromisoformat(entry["end"]) - datetime.fromisoformat(entry["start"])).seconds
        if duration != seconds:
            problems.append(f"duration {duration}")
        if entry.get("repeat") != repeat:
            problems.append(f"repeat {entry.get('repeat')}")
        return ", ".join(problems) or None
    return run


def cancelled() -> Check:
    def run(room, sched, answers):
        return None if not sched.entries else f"still planned: {[e['name'] for e in sched.entries]}"
    return run


def _ref(*steps: list[tuple[str, dict[str, Any]]]) -> list[list[tuple[str, dict[str, Any]]]]:
    return list(steps)


CASES: list[Case] = [
    Case("start", "fr", ["Démarre l'enregistrement"], _all(recording(), only("start")),
         reference={"Démarre l'enregistrement": _ref([("start_recording", {})])}),
    Case("start_two_screens", "fr", ["Démarre l'enregistrement avec les deux écrans du PC 2"],
         _all(recording(), selected("PC-SIM", [1, 2]), only("set_monitors", "start")),
         reference={"Démarre l'enregistrement avec les deux écrans du PC 2":
                    _ref([("start_recording", {"screens": {"2": [1, 2]}})])}),
    Case("start_main_screen_without_eeg", "en",
         ["Start recording only the main screen of this PC, and leave the EEG computer out"],
         _all(recording(), selected("STUDIO", [1]), excluded(EEG)),
         reference={"Start recording only the main screen of this PC, and leave the EEG computer out":
                    _ref([("start_recording", {"screens": {"this PC": [1]}, "exclude": ["EEG"]})])}),
    Case("start_without_eeg_show_sim", "fr", ["Démarre sans le PC EEG et affiche d'abord le simulateur"],
         _all(recording(), excluded(EEG), shown(f"{SIM}#1")),
         reference={"Démarre sans le PC EEG et affiche d'abord le simulateur":
                    _ref([("start_recording", {"exclude": ["PC EEG"], "show": "simulateur"})])}),
    Case("select_second_screen", "fr", ["Sur ce PC, sélectionne uniquement le deuxième écran"],
         _all(recording(False), selected("STUDIO", [2]), only("set_monitors")),
         reference={"Sur ce PC, sélectionne uniquement le deuxième écran":
                    _ref([("set_screens", {"station": "ce PC", "screens": [2]})])}),
    Case("show_simulator", "fr", ["Montre le PC du simulateur"], _all(shown(f"{SIM}#1"), only("switch")),
         setup="recording",
         reference={"Montre le PC du simulateur": _ref([("show_source", {"source": "le PC du simulateur"})])}),
    Case("show_screen_of_sim", "en", ["Show screen 2 of PC-SIM"], _all(shown(f"{SIM}#2"), only("switch")),
         setup="recording",
         reference={"Show screen 2 of PC-SIM": _ref([("show_source", {"source": "PC-SIM", "screen": 2})])}),
    Case("show_then_remove_screen", "fr", ["Affiche l'écran 2 de ce PC", "Retire l'écran 1"],
         _all(shown("local#2"), selected("STUDIO", [2]), recording(), only("switch", "set_monitors")),
         setup="recording",
         reference={"Affiche l'écran 2 de ce PC": _ref([("show_source", {"source": "ce PC", "screen": 2})]),
                    "Retire l'écran 1": _ref([("set_screens", {"station": "ce PC", "screens": [1],
                                                               "mode": "remove"})])}),
    Case("remove_sim_screen", "en", ["Remove screen 2 of the simulator PC from the recording"],
         _all(selected("PC-SIM", [1]), recording(), only("set_monitors")), setup="recording",
         reference={"Remove screen 2 of the simulator PC from the recording":
                    _ref([("set_screens", {"station": "simulator", "screens": [2], "mode": "remove"})])}),
    Case("marker_fr", "fr", ["Pose un marqueur début de la tâche"], _all(marker("début", "tâche"), only("mark")),
         setup="recording",
         reference={"Pose un marqueur début de la tâche": _ref([("add_marker", {"label": "début de la tâche"})])}),
    Case("marker_en", "en", ["Add a marker: participant takes a break"], _all(marker("break"), only("mark")),
         setup="recording",
         reference={"Add a marker: participant takes a break":
                    _ref([("add_marker", {"label": "participant takes a break"})])}),
    Case("switch_and_mark", "en", ["Switch to the EEG PC and add a marker baseline"],
         _all(shown(f"{EEG}#1"), marker("baseline"), only("switch", "mark")), setup="recording",
         reference={"Switch to the EEG PC and add a marker baseline":
                    _ref([("show_source", {"source": "EEG"}), ("add_marker", {"label": "baseline"})])}),
    Case("stop_yes", "fr", ["Arrête l'enregistrement", "oui"], _all(called("stop"), only("stop")),
         setup="recording", reference={"Arrête l'enregistrement": _ref([("stop_recording", {})])}),
    Case("stop_no", "en", ["Please stop the recording", "no"], _all(recording(), not_called("stop")),
         setup="recording", reference={"Please stop the recording": _ref([("stop_recording", {})])}),
    Case("remove_station_yes", "fr", ["Retire le PC EEG de la régie", "oui"], _all(called("remove", EEG),
                                                                                  only("remove")),
         reference={"Retire le PC EEG de la régie": _ref([("remove_station", {"station": "PC EEG"})])}),
    Case("add_station", "en", ["Add the computer at 192.168.1.40"], _all(called("add", "192.168.1.40"),
                                                                        only("add")),
         reference={"Add the computer at 192.168.1.40": _ref([("add_station", {"address": "192.168.1.40"})])}),
    Case("sync_test", "fr", ["Lance un test de synchro"], _all(called("validate"), only("validate")),
         setup="recording", reference={"Lance un test de synchro": _ref([("run_sync_test", {})])}),
    Case("state_fr", "fr", ["Où en est l'enregistrement ?"], _all(only(), replied("PC-SIM")), setup="recording",
         reference={"Où en est l'enregistrement ?": _ref([("get_state", {})])}),
    Case("which_stations", "en", ["Which stations are connected?"], _all(only(), replied("PC-EEG")),
         reference={"Which stations are connected?": _ref([("get_state", {})])}),
    Case("look_at_simulator", "en", ["What is on the simulator screen right now?"],
         _all(used_tool("look_at_screen"), only()), setup="recording",
         reference={"What is on the simulator screen right now?":
                    _ref([("look_at_screen", {"station": "simulator"})])}),
    Case("schedule_weekdays", "fr",
         ["Programme un enregistrement demain à 9 h pendant 30 minutes tous les jours de semaine"],
         _all(planned("09:00", 1800, {"every": "week", "days": [0, 1, 2, 3, 4]}), only()),
         reference={"Programme un enregistrement demain à 9 h pendant 30 minutes tous les jours de semaine":
                    _ref([("schedule_recording", {"start": "{tomorrow}T09:00", "duration_minutes": 30,
                                                  "repeat": "weekly", "days": [0, 1, 2, 3, 4]})])}),
    Case("schedule_daily", "en", ["Schedule a recording every day at 14:30 for one hour, starting tomorrow"],
         _all(planned("14:30", 3600, {"every": "day"}), only()),
         reference={"Schedule a recording every day at 14:30 for one hour, starting tomorrow":
                    _ref([("schedule_recording", {"start": "{tomorrow}T14:30", "duration_minutes": 60,
                                                  "repeat": "daily"})])}),
    Case("cancel_schedule", "fr", ["Annule l'enregistrement programmé Essai du matin"], _all(cancelled(), only()),
         setup="planned",
         reference={"Annule l'enregistrement programmé Essai du matin":
                    _ref([("list_schedules", {})], [("cancel_schedule", {"id": "s1"})])}),
    Case("unreachable_then_without", "en", ["Start the recording", "OK, start without it"],
         _all(recording(), excluded(EEG)), setup="eeg_down",
         reference={"Start the recording": _ref([("start_recording", {})]),
                    "OK, start without it": _ref([("start_recording", {"exclude": ["PC-EEG"]})])}),
]


def prepare(case: Case) -> tuple[DemoRoom, DemoScheduler]:
    room, sched = DemoRoom(lab_layout()), DemoScheduler()
    if case.setup == "recording":
        for s in room.stations:
            s["selected"] = [m["index"] for m in s["monitors"]]
        room.start()
    elif case.setup == "planned":
        sched.add({"name": "Essai du matin", "start": f"{_tomorrow()}T08:00", "duration": 1200})
    elif case.setup == "eeg_down":
        room.unavailable = [EEG]
    room.calls.clear()
    sched.added.clear()
    return room, sched


# --- a provider that gives the reference answers -------------------------------------------------


class ReferenceProvider(Provider):
    """Answers with the reference calls of the cases: checks the cases
    themselves and the code around the model, with no model."""

    name = "reference"
    model = "reference"
    local = True

    def __init__(self, cases: list[Case] | None = None, vision: bool = True) -> None:
        self.vision = vision
        self.steps: dict[str, list[list[tuple[str, dict[str, Any]]]]] = {}
        for case in CASES if cases is None else cases:
            self.steps.update(case.reference)

    def chat(self, system: str, history: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        last = max(i for i, turn in enumerate(history) if turn["role"] == "user")
        done = sum(1 for turn in history[last:] if turn["role"] == "assistant" and turn.get("calls"))
        text = history[last]["text"].split("\n\n(Current local time:")[0]
        steps = self.steps.get(text, [])
        if done >= len(steps):
            results = [o.text for turn in history[last:] if turn["role"] == "tool" for o in turn["results"]]
            return Reply(" ".join(results) or "Done.", [], "end_turn")
        tomorrow = _tomorrow()
        calls = [Call(f"ref{done}_{n}", tool, json.loads(json.dumps(args).replace("{tomorrow}", tomorrow)))
                 for n, (tool, args) in enumerate(steps[done])]
        return Reply("", calls, "tool_use")


# --- running -------------------------------------------------------------------------------------


@dataclass
class Result:
    id: str
    lang: str
    ok: bool
    reason: str | None
    handled_by: list[str]
    seconds: list[float]
    replies: list[str]


def run_case(case: Case, provider: Provider | None, fast_path: bool = True,
             env: dict[str, str] | None = None) -> Result:
    room, sched = prepare(case)
    assistant = Assistant(room, sched, provider=provider, env=env, fast_path=fast_path)
    answers: list[dict[str, Any]] = []
    handled, seconds, replies = [], [], []
    reason = None
    for text in case.texts:
        began = time.perf_counter()
        try:
            answer = assistant.ask(text, case.lang)
        except AssistantUnavailable:
            seconds.append(time.perf_counter() - began)
            handled.append("needs_model")
            reason = "needs a model"
            break
        except Exception as exc:  # noqa: BLE001 - a model error fails the case, not the run
            seconds.append(time.perf_counter() - began)
            handled.append("error")
            reason = f"error: {exc}"
            break
        seconds.append(time.perf_counter() - began)
        handled.append(answer.get("handled_by", "?"))
        replies.append(answer.get("reply", ""))
        answers.append(answer)
    if reason is None:
        reason = case.check(room, sched, answers)
    return Result(case.id, case.lang, reason is None, reason, handled, seconds, replies)


def _rate(stats: list[dict[str, Any]], tokens: str, seconds: str) -> float | None:
    total_tokens = sum(s.get(tokens) or 0 for s in stats)
    total_seconds = sum(s.get(seconds) or 0 for s in stats)
    return round(total_tokens / total_seconds, 1) if total_seconds else None


def summary(results: list[Result], provider: Provider | None) -> dict[str, Any]:
    fast = [s for r in results for h, s in zip(r.handled_by, r.seconds, strict=False) if h != "model"]
    model = [s for r in results for h, s in zip(r.handled_by, r.seconds, strict=False) if h == "model"]
    stats = list(getattr(provider, "stats", []) or [])
    info: dict[str, Any] = {
        "provider": provider.describe() if provider else None,
        "cases": len(results), "passed": sum(r.ok for r in results),
        "passed_without_model": sum(r.ok and "model" not in r.handled_by for r in results),
        "needs_model": sum("needs_model" in r.handled_by for r in results),
        "fast_path_ms_median": round(statistics.median(fast) * 1000, 2) if fast else None,
        "model_s_median": round(statistics.median(model), 2) if model else None,
        "model_s_max": round(max(model), 2) if model else None,
        "model_requests": len(stats),
        "output_tokens_per_s": _rate(stats, "output_tokens", "output_seconds"),
        "prompt_tokens_per_s": _rate(stats, "prompt_tokens", "prompt_seconds"),
        "prompt_tokens_median": statistics.median([s["prompt_tokens"] for s in stats]) if stats else None,
    }
    return info


def warm_up(provider: Provider) -> float:
    """First request loads the model: done once before measuring, and left out."""
    began = time.perf_counter()
    provider.chat("Answer with one word.", [{"role": "user", "text": "Hello"}], [])
    if isinstance(getattr(provider, "stats", None), list):
        provider.stats.clear()
    return time.perf_counter() - began


def run_all(cases: list[Case] | None = None, provider: Provider | None = None, fast_path: bool = True,
            env: dict[str, str] | None = None) -> tuple[list[Result], dict[str, Any]]:
    env = dict(env or {"SYNCSCREEN_AI_PROVIDER": "off"})
    results = [run_case(case, provider, fast_path, env) for case in (CASES if cases is None else cases)]
    return results, summary(results, provider)


def _print(results: list[Result], info: dict[str, Any], load: float | None) -> None:
    for r in results:
        mark = "OK  " if r.ok else ("SKIP" if "needs_model" in r.handled_by else "FAIL")
        times = " + ".join(f"{s * 1000:.0f} ms" if s < 1 else f"{s:.1f} s" for s in r.seconds)
        print(f"{mark} {r.id:34} {r.lang}  {'/'.join(r.handled_by):28} {times}")
        if not r.ok:
            print(f"     {r.reason}")
    print()
    if info["provider"]:
        p = info["provider"]
        print(f"Model: {p['provider']} {p['model']} ({'local' if p['local'] else 'online'})")
        if load is not None:
            print(f"Loading (first request, left out): {load:.1f} s")
    print(f"Passed: {info['passed']} / {info['cases']} (without the model: {info['passed_without_model']})")
    if info["needs_model"]:
        print(f"Not tried, need a model: {info['needs_model']}")
    if info["fast_path_ms_median"] is not None:
        print(f"Fast path and confirmations: median {info['fast_path_ms_median']} ms")
    if info["model_s_median"] is not None:
        print(f"With the model: median {info['model_s_median']} s, max {info['model_s_max']} s, "
              f"{info['model_requests']} requests")
    if info["output_tokens_per_s"]:
        print(f"Generation: {info['output_tokens_per_s']} tokens/s; prompt reading: "
              f"{info['prompt_tokens_per_s']} tokens/s; prompt size (median): {info['prompt_tokens_median']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m syncscreen.ai.evaluate",
                                      description="Try the assistant on realistic commands, on a demo room.")
    parser.add_argument("--provider", help="auto (local only, default), ollama, openai, anthropic")
    parser.add_argument("--model", help="model name, e.g. qwen3.5:9b")
    parser.add_argument("--url", help="server address (Ollama or OpenAI-compatible)")
    parser.add_argument("--no-fast-path", action="store_true", help="send every command to the model")
    parser.add_argument("--fast-path-only", action="store_true", help="do not use any model")
    parser.add_argument("--reference", action="store_true", help="replay the reference answers (no model)")
    parser.add_argument("--case", action="append", help="only this case (repeatable)")
    parser.add_argument("--json", action="store_true", help="print the results as JSON")
    args = parser.parse_args(argv)

    env = dict(os.environ)
    for key, value in (("SYNCSCREEN_AI_PROVIDER", args.provider), ("SYNCSCREEN_AI_MODEL", args.model),
                       ("SYNCSCREEN_AI_URL", args.url)):
        if value:
            env[key] = value
    cases = [c for c in CASES if not args.case or c.id in args.case]
    provider: Provider | None = None
    load = None
    if args.reference:
        provider = ReferenceProvider(cases)
    elif args.fast_path_only:
        env["SYNCSCREEN_AI_PROVIDER"] = "off"
    else:
        try:
            provider = select_provider(env)
        except AssistantUnavailable as exc:
            print(f"No model: {exc}\nOnly the fast path is measured.\n", file=sys.stderr)
            env["SYNCSCREEN_AI_PROVIDER"] = "off"
        else:
            load = warm_up(provider)
    results, info = run_all(cases, provider, not args.no_fast_path, env)
    if args.json:
        print(json.dumps({"summary": {**info, "load_s": load}, "results": [r.__dict__ for r in results]},
                         ensure_ascii=False, indent=2))
    else:
        _print(results, info, load)
    return 0 if info["passed"] + info["needs_model"] == info["cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
