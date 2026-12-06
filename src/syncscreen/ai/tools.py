"""Tools that let an AI model drive SyncScreen.

One registry serves every consumer: the built-in assistant (whatever the
model provider), the fast path without model, the MCP server and the
LangChain adapter. Each tool has a name, a description, a strict JSON schema
for its arguments and a handler that acts on the control room (and on the
scheduler, when one is given).

The deterministic work is done here, in code, so that a small local model is
enough: station and screen names are resolved ("PC 2", "ce PC", "le PC du
simulateur", "écran principal", "second screen"), arguments are checked, and
every error message says how to fix the call.

The handlers only use the public contract of the control room: ``state``,
``start``, ``stop``, ``switch``, ``set_monitors``, ``mark``, ``add``,
``remove``, ``preview`` and ``validate``. A "source" is one screen of one
station, with the id ``"<station id>#<screen index>"``.
"""
from __future__ import annotations

import base64
import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

PREVIEW_WIDTH = 1024
MAX_LABEL = 200

# Tools that the built-in assistant runs only after the user confirmed.
NEEDS_CONFIRMATION = {"stop_recording", "remove_station"}

LOCAL_WORDS = {"local", "this pc", "ce pc", "this computer", "cet ordinateur", "ce poste", "here", "ici",
               "my pc", "mon pc", "le pc local", "this station", "cette station", "ce pc ci", "ce pc la"}
ARTICLES = {"le", "la", "les", "l", "du", "de", "des", "d", "the", "of", "a", "an", "un", "une", "sur", "on"}
STATION_WORDS = {"pc", "station", "poste", "ordinateur", "computer", "machine", "n", "no", "numero", "number"}
NUMBER_WORDS = {"un": 1, "one": 1, "deux": 2, "two": 2, "trois": 3, "three": 3, "quatre": 4, "four": 4,
                "cinq": 5, "five": 5, "six": 6, "sept": 7, "seven": 7, "huit": 8, "eight": 8, "neuf": 9,
                "nine": 9}
ORDINALS = {"premier": 1, "premiere": 1, "first": 1, "1er": 1, "1re": 1, "deuxieme": 2, "second": 2,
            "seconde": 2, "2e": 2, "2eme": 2, "2nd": 2, "troisieme": 3, "third": 3, "3e": 3, "3eme": 3, "3rd": 3,
            "quatrieme": 4, "fourth": 4, "4e": 4, "4th": 4}
PRIMARY_WORDS = {"primary", "principal", "main", "principale"}
ALL_WORDS = {"all", "tous", "toutes", "both", "les deux", "tout"}
DAY_NAMES = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
    "lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3, "vendredi": 4, "samedi": 5, "dimanche": 6,
}

_EMPTY = {"type": "object", "properties": {}, "additionalProperties": False}
_STATION = {"type": "string",
            "description": "Station: its number (\"2\"), its name (\"PC-SIM\"), its id, or \"this PC\"."}
_SCREEN = {"type": "integer",
           "description": "Screen index of that station, as listed by get_state (1 is usually the primary screen)."}
_SCREENS = {"type": "array", "items": {"type": "integer"},
            "description": "Screen indexes, as listed by get_state, e.g. [1, 2]."}


class ToolError(RuntimeError):
    """A tool could not do what was asked. The message is shown to the model."""


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    schema: dict[str, Any]
    needs_scheduler: bool = False

    def spec(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.schema}


@dataclass
class ToolResult:
    """What a tool gives back: text for the model, an optional JPEG image,
    and a short summary for the interface. ``params`` are the variable parts
    of the summary, so the page can say it in its own language."""

    text: str
    summary: str
    image: bytes | None = None
    ok: bool = True
    params: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {"ok": self.ok, "text": self.text, "summary": self.summary, "params": self.params,
                "image": base64.standard_b64encode(self.image).decode("ascii") if self.image else None,
                "media_type": "image/jpeg" if self.image else None}


TOOLS: list[ToolDef] = [
    ToolDef("get_state",
            "Read the control room: stations (number, name, id, status), their screens (index, size, primary, "
            "selected, recording), the sources that can be shown, the source shown now and the session state. "
            "Call it when a station or a screen named by the user is unclear.", _EMPTY),
    ToolDef("start_recording",
            "Start recording on every station. By default each station records its selected screens. "
            "Use 'screens' to choose screens at the same time, 'exclude' to leave stations out, 'show' for the "
            "source shown first. Example: 'start with both screens of PC 2' gives screens={\"2\": [1, 2]}.",
            {"type": "object", "properties": {
                "show": {"type": "string", "description": "Source or station shown first."},
                "show_screen": _SCREEN,
                "screens": {"type": "object", "additionalProperties": _SCREENS,
                            "description": "Screens to record per station before starting, "
                                           "e.g. {\"2\": [1, 2], \"this PC\": [1]}."},
                "exclude": {"type": "array", "items": {"type": "string"},
                            "description": "Stations to leave out of the recording."}},
             "additionalProperties": False}),
    ToolDef("stop_recording",
            "Stop the recording on every station and assemble the final video. SyncScreen asks the user "
            "to confirm by itself: call it as soon as the user asks to stop.", _EMPTY),
    ToolDef("show_source",
            "Show one screen in the video from now on. A station alone means its first recorded screen. "
            "Examples: 'show PC 2' gives source='2'; 'show screen 2 of this PC' gives source='this PC', screen=2.",
            {"type": "object", "properties": {
                "source": {"type": "string",
                           "description": "Source id or label, or a station number, name or 'this PC'."},
                "screen": _SCREEN},
             "required": ["source"], "additionalProperties": False}),
    ToolDef("set_screens",
            "Choose which screens of one station are recorded. mode 'set' (default) gives the full list, "
            "'add' adds screens, 'remove' removes them. Works before a recording (selection) and during one "
            "(at once). A station left with no screen leaves the recording. Examples: 'record both screens of "
            "PC 2' gives station='2', screens=[1, 2]; 'remove screen 1 of PC 2' gives station='2', screens=[1], "
            "mode='remove'.",
            {"type": "object", "properties": {
                "station": _STATION,
                "screens": _SCREENS,
                "mode": {"type": "string", "enum": ["set", "add", "remove"],
                         "description": "set (default), add or remove."}},
             "required": ["station", "screens"], "additionalProperties": False}),
    ToolDef("add_marker",
            "Add a time marker to the recording, at an event of the experiment. Only during a recording.",
            {"type": "object", "properties": {
                "label": {"type": "string", "description": "Short text describing the event, in the user's words."}},
             "required": ["label"], "additionalProperties": False}),
    ToolDef("add_station",
            "Add another computer running SyncScreen to the control room, by IP address (port 5000 by default).",
            {"type": "object", "properties": {
                "address": {"type": "string", "description": "For example 192.168.1.20 or 192.168.1.20:5000."}},
             "required": ["address"], "additionalProperties": False}),
    ToolDef("remove_station",
            "Remove a station from the control room. Its recordings stay on that computer. SyncScreen asks the "
            "user to confirm by itself.",
            {"type": "object", "properties": {"station": _STATION},
             "required": ["station"], "additionalProperties": False}),
    ToolDef("run_sync_test",
            "During a recording, flash every recorded screen a few times. After the recording, the flashes "
            "measure the real alignment of the videos.",
            {"type": "object", "properties": {
                "count": {"type": "integer", "description": "Number of flashes, 1 to 20 (default 5)."}},
             "additionalProperties": False}),
    ToolDef("look_at_screen",
            "Get a current image of one screen, to see what it shows. Use it only when the user asks what is "
            "on a screen or when you need to see it.",
            {"type": "object", "properties": {"station": _STATION, "screen": _SCREEN},
             "required": ["station"], "additionalProperties": False}),
    ToolDef("schedule_recording",
            "Plan a recording that starts by itself at a local date and time, once or repeated. Give 'end' or "
            "'duration_minutes'. Weekdays (Monday to Friday) are repeat='weekly', days=[0, 1, 2, 3, 4]. "
            "Example: 'tomorrow at 9 for 30 minutes every weekday' gives start=<tomorrow>T09:00, "
            "duration_minutes=30, repeat='weekly', days=[0, 1, 2, 3, 4].",
            {"type": "object", "properties": {
                "name": {"type": "string", "description": "Short name of the planned recording."},
                "start": {"type": "string", "description": "Local start, ISO format, e.g. 2026-12-07T09:00."},
                "end": {"type": "string", "description": "Local end, ISO format."},
                "duration_minutes": {"type": "number", "description": "Duration in minutes."},
                "repeat": {"type": "string", "enum": ["once", "daily", "weekly"],
                           "description": "Repetition (default once)."},
                "days": {"type": "array", "items": {"type": "integer"},
                         "description": "For weekly: days 0 (Monday) to 6 (Sunday). Default: the start day."},
                "screens": {"type": "object", "additionalProperties": _SCREENS,
                            "description": "Screens to record per station, e.g. {\"2\": [1, 2]}. "
                                           "Default: the selection at that time."},
                "show": {"type": "string", "description": "Source or station shown first."}},
             "required": ["start"], "additionalProperties": False},
            needs_scheduler=True),
    ToolDef("list_schedules", "Planned recordings and the next starts.", _EMPTY, needs_scheduler=True),
    ToolDef("cancel_schedule",
            "Cancel a planned recording, by its id or its exact name (see list_schedules).",
            {"type": "object", "properties": {
                "id": {"type": "string", "description": "Id (or exact name) of the planned recording."}},
             "required": ["id"], "additionalProperties": False},
            needs_scheduler=True),
]

TOOL_NAMES = [t.name for t in TOOLS]


def tool_specs(with_schedule: bool = True) -> list[dict[str, Any]]:
    """The tool list as plain data (name, description, input_schema)."""
    return [t.spec() for t in TOOLS if with_schedule or not t.needs_scheduler]


# --- resolution of stations and screens ------------------------------------------------


def fold(text: Any) -> str:
    """Lower case, no accents, single spaces, plain apostrophes."""
    raw = str(text if text is not None else "").replace("’", "'")
    plain = "".join(c for c in unicodedata.normalize("NFKD", raw) if not unicodedata.combining(c))
    return " ".join(plain.lower().split())


def words(text: Any) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def number_of(word: str) -> int | None:
    if word.isdigit():
        return int(word)
    return NUMBER_WORDS.get(word, ORDINALS.get(word))


def _station(state: dict[str, Any], station_id: str) -> dict[str, Any]:
    return next((s for s in state.get("stations") or [] if s.get("id") == station_id), {})


def _close(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)))


def resolve_station(state: dict[str, Any], text: Any) -> str:
    """Station id from a number ("2", "PC 2", "le deuxième PC"), an id, a name
    (exact, or by words: "le PC du simulateur" finds "PC-SIM"), an address or "this PC"."""
    query = fold(text)
    if not query:
        raise ValueError("No station given")
    stations = state.get("stations") or []
    for s in stations:
        if query in (fold(s.get("id")), fold(s.get("name")), fold(s.get("address"))):
            return s["id"]
    tokens = [w for w in words(query) if w not in ARTICLES]
    if query in LOCAL_WORDS or " ".join(tokens) in LOCAL_WORDS:
        local = [s for s in stations if s.get("local") or s.get("here")]
        if local:
            return local[0]["id"]
    numbers = [n for n in (number_of(w) for w in tokens) if n is not None]
    rest = [w for w in tokens if number_of(w) is None and w not in STATION_WORDS]
    if len(numbers) == 1 and not rest and 1 <= numbers[0] <= len(stations):
        return stations[numbers[0] - 1]["id"]
    if rest:
        found = [s for s in stations
                 if all(any(_close(w, n) for n in words(s.get("name"))) for w in rest)]
        if len(found) == 1:
            return found[0]["id"]
    names = ", ".join(f"{n}. {s.get('name')} ({s.get('id')})" for n, s in enumerate(stations, start=1))
    raise ValueError(f"Unknown or ambiguous station '{text}'. Stations: {names or 'none'}. "
                     "Use the number or the exact name.")


def screen_index(state: dict[str, Any], station_id: str, screen: Any) -> int:
    """Screen index from an index (2), or words ("écran principal", "second screen", "écran 2")."""
    station = _station(state, station_id)
    monitors = sorted(station.get("monitors") or [], key=lambda m: m.get("index", 0))
    known = [m.get("index") for m in monitors]
    name = station.get("name", station_id)
    index: int | None = None
    if isinstance(screen, bool):
        index = None
    elif isinstance(screen, (int, float)) and float(screen).is_integer():
        index = int(screen)
    else:
        tokens = words(screen)
        if PRIMARY_WORDS & set(tokens):
            primary = [m.get("index") for m in monitors if m.get("primary")]
            index = primary[0] if primary else (known[0] if known else 1)
        elif {"dernier", "derniere", "last"} & set(tokens) and known:
            index = known[-1]
        else:
            ordinal = [ORDINALS[w] for w in tokens if w in ORDINALS]
            numbers = [number_of(w) for w in tokens if number_of(w) is not None]
            if ordinal and known and ordinal[0] <= len(known):
                index = known[ordinal[0] - 1]
            elif numbers:
                index = numbers[0]
    if index is None:
        raise ValueError(f"Invalid screen '{screen}' for {name}: give its index from get_state")
    if known and index not in known:
        raise ValueError(f"Unknown screen {index} on {name}. Screens of {name}: {known}")
    return index


def _all_screens(state: dict[str, Any], station_id: str) -> list[int]:
    return [m.get("index") for m in _station(state, station_id).get("monitors") or []]


def screen_list(state: dict[str, Any], station_id: str, values: Any) -> list[int]:
    """A list of screen indexes; "all" / "les deux" means every screen of the station."""
    if isinstance(values, str) and fold(values) in ALL_WORDS:
        return _all_screens(state, station_id)
    items = _as_list(values)
    if any(isinstance(v, str) and fold(v) in ALL_WORDS for v in items):
        return _all_screens(state, station_id)
    result: list[int] = []
    for value in items:
        index = screen_index(state, station_id, value)
        if index not in result:
            result.append(index)
    return result


def resolve_source(state: dict[str, Any], text: Any, screen: Any = None) -> str:
    """Source id ("<station>#<screen>") or bare station id from what the user or the model said."""
    query = fold(text)
    if not query:
        raise ValueError("No source given")
    if screen is None:
        for src in state.get("sources") or []:
            if query in (fold(src.get("id")), fold(src.get("label"))):
                return src["id"]
    station_part, sep, monitor = str(text).strip().rpartition("#")
    if sep and monitor.strip().isdigit() and station_part.strip():
        station_id = resolve_station(state, station_part)
        return f"{station_id}#{screen_index(state, station_id, int(monitor))}"
    station_id = resolve_station(state, text)
    if screen is None:
        return station_id
    return f"{station_id}#{screen_index(state, station_id, screen)}"


def station_name(state: dict[str, Any], station_id: str) -> str:
    station = _station(state, station_id)
    return str(station.get("name")) if station else station_id


def source_label(state: dict[str, Any], source: str | None) -> str:
    if not source:
        return "nothing"
    for src in state.get("sources") or []:
        if src.get("id") == source:
            return str(src.get("label") or src.get("name") or source)
    station_id, _, monitor = source.rpartition("#")
    if not station_id:
        return station_name(state, source)
    return f"{station_name(state, station_id)} screen {monitor}"


def _count(value: Any) -> Any:
    return len(value) if isinstance(value, (list, tuple)) else value


def describe_state(state: dict[str, Any]) -> dict[str, Any]:
    """Compact view of the control room for a model."""
    stations = []
    for number, s in enumerate(state.get("stations") or [], start=1):
        selected = set(s.get("selected") or [])
        active = set(s.get("active") or [])
        screens = [{"index": m.get("index"), "size": f"{m.get('width')}x{m.get('height')}",
                    "primary": bool(m.get("primary")), "selected": m.get("index") in selected,
                    "recording": m.get("index") in active} for m in s.get("monitors") or []]
        entry = {"number": number, "id": s.get("id"), "name": s.get("name"), "this_pc": bool(s.get("local")),
                 "status": s.get("status"), "screens": screens, "in_session": bool(s.get("in_session"))}
        if s.get("error"):
            entry["error"] = s["error"]
        stations.append(entry)
    shown = state.get("shown")
    sources = [{"id": src.get("id"), "label": src.get("label") or src.get("name"),
                "recording": bool(src.get("recording")), "shown": src.get("id") == shown}
               for src in state.get("sources") or []]
    session = state.get("session")
    summary = None
    if session:
        summary = {"name": session.get("name"), "state": session.get("state"),
                   "duration_s": session.get("duration"), "switches": _count(session.get("switches")),
                   "markers": _count(session.get("markers") or [])}
    return {"stations": stations, "sources": sources, "shown": shown, "session": summary,
            "notice": state.get("notice")}


# --- argument helpers -------------------------------------------------------------------


def _as_list(value: Any) -> list[Any]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str):
        return [part for part in re.split(r"[,;]\s*|\s+(?:et|and)\s+", value) if part.strip()]
    return [value]


def _local_iso(text: Any, field: str) -> str:
    try:
        moment = datetime.fromisoformat(str(text).strip())
    except ValueError:
        raise ValueError(f"Invalid {field} '{text}': use the ISO format, e.g. 2026-12-07T09:00") from None
    if moment.tzinfo is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    return moment.strftime("%Y-%m-%dT%H:%M")


def _day(value: Any) -> int:
    if isinstance(value, str) and fold(value) in DAY_NAMES:
        return DAY_NAMES[fold(value)]
    try:
        day = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid day '{value}': use 0 (Monday) to 6 (Sunday)") from None
    if not 0 <= day <= 6:
        raise ValueError(f"Invalid day {day}: use 0 (Monday) to 6 (Sunday)")
    return day


def check_args(tool: ToolDef, args: Any) -> dict[str, Any]:
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ValueError(f"Arguments of {tool.name} must be an object")
    known = tool.schema.get("properties", {})
    unknown = [key for key in args if key not in known]
    if unknown:
        raise ValueError(f"Unknown argument(s) for {tool.name}: {', '.join(unknown)}. "
                         f"Allowed: {', '.join(known) or 'none'}")
    missing = [key for key in tool.schema.get("required", []) if args.get(key) in (None, "")]
    if missing:
        raise ValueError(f"Missing argument(s) for {tool.name}: {', '.join(missing)}")
    for key, value in args.items():
        expected = known[key].get("type")
        if expected == "string" and value is not None and not isinstance(value, (str, int, float)):
            raise ValueError(f"{tool.name}: '{key}' must be a string")
        if expected == "object" and value not in (None, "") and not isinstance(value, dict):
            raise ValueError(f"{tool.name}: '{key}' must be an object")
        if "enum" in known[key] and value not in (None, "") and str(value) not in known[key]["enum"]:
            raise ValueError(f"{tool.name}: '{key}' must be one of {', '.join(known[key]['enum'])}")
    return args


# --- the toolbox ------------------------------------------------------------------------


class Toolbox:
    """The tools bound to one control room (and optionally one scheduler)."""

    def __init__(self, room: Any, scheduler: Any = None, preview_width: int = PREVIEW_WIDTH):
        self.room = room
        self.scheduler = scheduler
        self.preview_width = preview_width
        self._handlers: dict[str, Callable[[dict[str, Any], bool], ToolResult]] = {
            t.name: getattr(self, f"_{t.name}") for t in TOOLS}

    def definitions(self) -> list[ToolDef]:
        return [t for t in TOOLS if self.scheduler is not None or not t.needs_scheduler]

    def specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in self.definitions()]

    def tool(self, name: str) -> ToolDef:
        tool = next((t for t in self.definitions() if t.name == name), None)
        if tool is None:
            raise ValueError(f"Unknown tool '{name}'. Tools: {', '.join(t.name for t in self.definitions())}")
        return tool

    def run(self, name: str, args: Any = None, vision: bool = True) -> ToolResult:
        """Run one tool. Raises on unknown tools, bad arguments and failures."""
        return self._handlers[name](check_args(self.tool(name), args), vision)

    def call_json(self, name: str, args: Any = None, vision: bool = True) -> dict[str, Any]:
        """Run one tool and never raise: errors come back as ``ok: false``
        (used by the HTTP route behind the MCP server and LangChain tools)."""
        try:
            return self.run(name, args, vision).to_json()
        except Exception as exc:  # noqa: BLE001 - the caller (a model) sees the error and can react
            text = str(exc) or type(exc).__name__
            return ToolResult(f"Error: {text}", text, ok=False).to_json()

    def describe_call(self, name: str, args: dict[str, Any]) -> str:
        """What a call would do, in plain English (used in confirmations)."""
        if name == "stop_recording":
            return "stop the recording"
        if name == "remove_station":
            state = self.room.state()
            try:
                return f"remove {station_name(state, resolve_station(state, args['station']))}"
            except (ValueError, KeyError):
                return f"remove {args.get('station')}"
        return name.replace("_", " ")

    # --- control room tools ---------------------------------------------------------

    def _get_state(self, args: dict[str, Any], vision: bool) -> ToolResult:
        return ToolResult(json.dumps(describe_state(self.room.state()), ensure_ascii=False), "read the state")

    def _apply_screens(self, state: dict[str, Any], screens: Any) -> list[str]:
        done = []
        for key, values in (screens or {}).items():
            station = resolve_station(state, key)
            chosen = screen_list(state, station, values)
            self.room.set_monitors(station, chosen)
            done.append(f"{station_name(state, station)}: screens {', '.join(map(str, chosen)) or 'none'}")
        return done

    def _start_recording(self, args: dict[str, Any], vision: bool) -> ToolResult:
        state = self.room.state()
        exclude = [resolve_station(state, x) for x in _as_list(args.get("exclude"))]
        chosen = self._apply_screens(state, args.get("screens"))
        if chosen:
            state = self.room.state()
        shown = resolve_source(state, args["show"], args.get("show_screen")) if args.get("show") else None
        try:
            after = self.room.start(shown, exclude or None)
        except Exception as exc:
            ids = getattr(exc, "ids", None)
            if ids:
                names = ", ".join(station_name(state, i) for i in ids)
                raise ToolError(f"{exc}. Unavailable: {names}. Ask the user whether to start without "
                                f"them (start_recording with exclude).") from exc
            raise
        after = after or state
        session = after.get("session") or {}
        extra = f" {'; '.join(chosen)}." if chosen else ""
        return ToolResult(f"Recording started (session {session.get('name', '?')}). "
                          f"Shown: {source_label(after, after.get('shown'))}.{extra}", "started the recording")

    def _stop_recording(self, args: dict[str, Any], vision: bool) -> ToolResult:
        self.room.stop()
        return ToolResult("Recording stopped; the final video is being assembled.", "stopped the recording")

    def _show_source(self, args: dict[str, Any], vision: bool) -> ToolResult:
        state = self.room.state()
        target = resolve_source(state, args["source"], args.get("screen"))
        after = self.room.switch(target) or state
        label = source_label(after, after.get("shown") or target)
        return ToolResult(f"Now showing {label}.", f"showed {label}",
                          params={"source": after.get("shown") or target, "name": label})

    def _set_screens(self, args: dict[str, Any], vision: bool) -> ToolResult:
        state = self.room.state()
        station = resolve_station(state, args["station"])
        asked = screen_list(state, station, args.get("screens"))
        card = _station(state, station)
        current = list((card.get("active") if card.get("in_session") else None) or card.get("selected") or [])
        mode = (args.get("mode") or "set").lower()
        if mode == "add":
            screens = current + [s for s in asked if s not in current]
        elif mode == "remove":
            missing = [s for s in asked if s not in current]
            if missing and len(missing) == len(asked):
                raise ValueError(f"Screen(s) {missing} of {station_name(state, station)} are not selected. "
                                 f"Selected now: {current}")
            screens = [s for s in current if s not in asked]
        else:
            screens = asked
        self.room.set_monitors(station, screens)
        name = station_name(state, station)
        params = {"station": station, "name": name, "screens": screens}
        if not screens:
            return ToolResult(f"{name}: no screen selected (it leaves the recording).", f"{name}: no screen",
                              params=params)
        listed = ", ".join(str(s) for s in screens)
        return ToolResult(f"{name}: screens {listed} selected.", f"{name}: screens {listed}", params=params)

    def _add_marker(self, args: dict[str, Any], vision: bool) -> ToolResult:
        label = " ".join(str(args["label"]).split())[:MAX_LABEL]
        self.room.mark(label, source="assistant")
        return ToolResult(f"Marker '{label}' added.", f"marker: {label}", params={"label": label})

    def _add_station(self, args: dict[str, Any], vision: bool) -> ToolResult:
        card = self.room.add(str(args["address"]).strip()) or {}
        name = card.get("name") or args["address"]
        return ToolResult(f"Station {name} added.", f"added {name}", params={"name": name})

    def _remove_station(self, args: dict[str, Any], vision: bool) -> ToolResult:
        state = self.room.state()
        station = resolve_station(state, args["station"])
        name = station_name(state, station)
        self.room.remove(station)
        return ToolResult(f"Station {name} removed from the control room.", f"removed {name}",
                          params={"name": name})

    def _run_sync_test(self, args: dict[str, Any], vision: bool) -> ToolResult:
        count = min(max(int(args.get("count") or 5), 1), 20)
        self.room.validate(count=count, interval=1.5)
        return ToolResult(f"Synchronization test started: {count} flashes, 1.5 s apart. "
                          "The result is measured after the recording.", "synchronization test",
                          params={"count": count})

    def _look_at_screen(self, args: dict[str, Any], vision: bool) -> ToolResult:
        state = self.room.state()
        station = resolve_station(state, args["station"])
        screen = screen_index(state, station, args["screen"]) if args.get("screen") not in (None, "") else None
        who = station_name(state, station) + (f" screen {screen}" if screen is not None else "")
        params = {"station": station, "name": station_name(state, station), "screen": screen, "blind": not vision}
        if not vision:
            return ToolResult(f"This model cannot see images, so no image of {who} was taken. "
                              "Describe the screen from get_state only.", f"could not look at {who}", params=params)
        jpeg = self.room.preview(station, self.preview_width, monitor=screen)
        return ToolResult(f"Current image of {who}.", f"looked at {who}", image=jpeg, params=params)

    # --- scheduler tools ------------------------------------------------------------

    def _schedule_recording(self, args: dict[str, Any], vision: bool) -> ToolResult:
        state = self.room.state()
        start = _local_iso(args["start"], "start")
        entry: dict[str, Any] = {"name": " ".join(str(args.get("name") or "").split())[:80]
                                 or f"Recording {start.replace('T', ' ')}", "start": start}
        if args.get("end"):
            end = _local_iso(args["end"], "end")
            if end <= start:
                raise ValueError("The end must come after the start")
            entry["end"] = end
        elif args.get("duration_minutes") not in (None, ""):
            minutes = float(args["duration_minutes"])
            if minutes <= 0:
                raise ValueError("The duration must be positive")
            entry["duration"] = int(round(minutes * 60))
        else:
            raise ValueError("Give the end time or the duration of the recording (ask the user if unknown)")
        repeat = fold(args.get("repeat") or "once")
        if repeat in ("daily", "day", "every day"):
            entry["repeat"] = {"every": "day"}
        elif repeat in ("weekly", "week", "every week"):
            days = sorted({_day(d) for d in _as_list(args.get("days"))})
            entry["repeat"] = {"every": "week",
                               "days": days or [datetime.fromisoformat(start).weekday()]}
        elif repeat not in ("once", "none", "no"):
            raise ValueError("repeat must be once, daily or weekly")
        if args.get("screens"):
            screens: dict[str, list[int]] = {}
            for key, values in args["screens"].items():
                station = resolve_station(state, key)
                screens[station] = screen_list(state, station, values)
            entry["screens"] = screens
        if args.get("show"):
            entry["shown"] = resolve_source(state, args["show"])
        stored = self.scheduler.add(entry) or entry
        text = (f"Planned '{stored.get('name', entry['name'])}' (id {stored.get('id', '?')}), "
                f"next start {stored.get('next_start') or start}.")
        return ToolResult(text, f"planned {stored.get('name', entry['name'])}",
                          params={"name": stored.get("name", entry["name"])})

    def _list_schedules(self, args: dict[str, Any], vision: bool) -> ToolResult:
        entries = list(self.scheduler.list() or [])
        upcoming = list(self.scheduler.next_runs(5) or [])
        data = {"now": datetime.now().strftime("%Y-%m-%dT%H:%M"), "schedules": entries, "next_runs": upcoming}
        return ToolResult(json.dumps(data, ensure_ascii=False, default=str), "read the schedule")

    def _cancel_schedule(self, args: dict[str, Any], vision: bool) -> ToolResult:
        wanted = str(args["id"]).strip()
        entries = list(self.scheduler.list() or [])
        match = next((e for e in entries if str(e.get("id")) == wanted), None)
        if match is None:
            named = [e for e in entries if fold(e.get("name")) == fold(wanted)]
            if len(named) != 1:
                known = ", ".join(f"{e.get('id')} ({e.get('name')})" for e in entries) or "none"
                raise ValueError(f"No single planned recording matches '{wanted}'. Planned: {known}")
            match = named[0]
        self.scheduler.remove(str(match["id"]))
        name = match.get("name") or match["id"]
        return ToolResult(f"Planned recording '{name}' cancelled.", f"cancelled {name}", params={"name": name})


def now_text(moment: datetime | None = None) -> str:
    """Local date and time with the day name, for the system prompt."""
    moment = moment or datetime.now()
    tomorrow = moment + timedelta(days=1)
    return (f"{moment.strftime('%Y-%m-%d %H:%M')} ({moment.strftime('%A')}; tomorrow is "
            f"{tomorrow.strftime('%Y-%m-%d')}, a {tomorrow.strftime('%A')})")
