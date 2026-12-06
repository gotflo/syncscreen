"""Recording scheduler: starts and stops recordings at planned times.

An entry plans one recording (one-time) or a recording that repeats every day
or on chosen weekdays. A background thread looks every ``tick`` seconds for an
occurrence whose start has come. It applies the chosen screens, starts the
control room, then stops it at the planned end.

Rules:

* Times are local wall-clock times without a time zone. A daily 09:00 entry
  starts when the clock shows 09:00, before and after a daylight saving
  change. The end is read on the clock too: a recording that spans the change
  lasts one hour less (spring) or one hour more (autumn). A start inside the
  hour skipped in spring is missed. In autumn, when an hour is repeated, each
  occurrence still runs only once.
* A start may be late by at most ``GRACE`` (60 s). Later than that (the PC was
  off or asleep, or the application was closed), the occurrence is skipped and
  noted as missed in the history.
* Only one recording runs at a time: enabled entries may not overlap. If a
  session is recording at a start, the occurrence is skipped. If the previous
  session is only being finished (files fetched, video assembled), the
  scheduler waits and starts late, keeping the planned end.
* If some stations cannot take part, the start is tried again once without
  them and the history names them.
* The scheduler stops only the session it started. If someone stopped it by
  hand, it does nothing more.

Entries, the last runs and the run in progress are kept in a JSON file.
"""
from __future__ import annotations

import json
import logging
import math
import re
import secrets
import threading
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from syncscreen.control import StationsUnavailable

log = logging.getLogger(__name__)

GRACE = 60.0
"""Seconds a start may be late. Beyond, the occurrence is missed."""
MIN_DURATION = 10
MAX_DURATION = 24 * 3600
MAX_ENTRIES = 200
HISTORY_SIZE = 50
NAME_MAX = 80
MIN_LEFT = 5.0
"""A late start (after waiting for the previous session) needs at least this many seconds left."""
STOP_ATTEMPTS = 3
MAX_MISSED_SCAN = 5000
FILE_VERSION = 1

EDITABLE = ("name", "start", "end", "duration", "repeat", "screens", "shown", "enabled")
TIMING = ("start", "end", "duration", "repeat")
RECORDING = ("starting", "recording")
FINISHING = ("stopping", "downloading", "assembling")

Entry = dict[str, Any]

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?")
_ID = re.compile(r"[0-9a-f]{4,32}")
_ONE_SECOND = timedelta(seconds=1)
_GRACE = timedelta(seconds=GRACE)


class UnknownEntry(LookupError, ValueError):
    """No scheduled recording has this id. Also a ValueError, so callers that
    only catch ValueError still get a clear message."""


class _CallTimeout(TimeoutError):
    """A control room call did not answer in time. The call may still finish later."""


# --- validation ---------------------------------------------------------------------------


def _short(value: Any) -> str:
    return repr(value)[:60]


def _iso(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text)


def parse_time(value: Any, field: str = "time") -> datetime:
    """A local date and time: ``2026-12-07T09:00`` (seconds optional) or a naive datetime."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            raise ValueError(f"{field} must be a local time without a time zone")
        return value.replace(microsecond=0)
    if not isinstance(value, str) or not _ISO.fullmatch(value.strip()):
        raise ValueError(f"{field} must be a local date and time like 2026-12-07T09:00, got {_short(value)}")
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(f"{field} is not a valid date and time: {_short(value)}") from None


def _default_name(start: datetime) -> str:
    return f"{start:%Y-%m-%d %H:%M}"


def _check_repeat(value: Any, start: datetime) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('repeat must be {"every": "day"} or {"every": "week", "days": [0, 2]}')
    unknown = sorted(str(k) for k in value if k not in ("every", "days"))
    if unknown:
        raise ValueError(f"Unknown repeat key(s): {', '.join(unknown)}. Allowed: every, days")
    every = value.get("every")
    if every == "day":
        if "days" in value:
            raise ValueError('repeat.days is only used with "every": "week"')
        return {"every": "day"}
    if every != "week":
        raise ValueError(f'repeat.every must be "day" or "week", got {_short(every)}')
    days = value.get("days", [start.weekday()])
    if (not isinstance(days, list) or not days
            or any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in days)):
        raise ValueError("repeat.days must be a non-empty list of weekdays from 0 (Monday) to 6 (Sunday)")
    return {"every": "week", "days": sorted(set(days))}


def _check_screens(value: Any) -> dict[str, list[int]] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or not value:
        raise ValueError('screens must map station ids to lists of monitor numbers, like {"local": [1]}')
    if len(value) > 64:
        raise ValueError("screens names too many stations (64 at most)")
    screens: dict[str, list[int]] = {}
    for station_id, monitors in value.items():
        if not isinstance(station_id, str) or not station_id.strip() or len(station_id) > 100:
            raise ValueError(f"screens: invalid station id {_short(station_id)}")
        if (not isinstance(monitors, list) or not monitors or len(monitors) > 16
                or any(isinstance(m, bool) or not isinstance(m, int) or m < 0 for m in monitors)):
            raise ValueError(f"screens[{station_id!r}] must be a non-empty list of monitor numbers (0 or more)")
        screens[station_id] = list(dict.fromkeys(monitors))
    return screens


def _normalize(data: Any) -> Entry:
    """Check the user fields of an entry and return its stored form
    (``start`` and ``duration``; ``end`` is derived)."""
    if not isinstance(data, dict):
        raise ValueError("A scheduled recording must be an object (a dict)")
    unknown = sorted(str(k) for k in data if k not in EDITABLE)
    if unknown:
        raise ValueError(f"Unknown key(s): {', '.join(unknown)}. Allowed: {', '.join(EDITABLE)}")
    if data.get("start") is None:
        raise ValueError("start is required, like 2026-12-07T09:00")
    start = parse_time(data["start"], "start")

    has_end, has_duration = data.get("end") is not None, data.get("duration") is not None
    if has_end and has_duration:
        raise ValueError("Give either end or duration (in seconds), not both")
    if not has_end and not has_duration:
        raise ValueError("Give an end (like 2026-12-07T10:00) or a duration in seconds")
    if has_end:
        end = parse_time(data["end"], "end")
        if end <= start:
            raise ValueError("end must be after start")
        seconds: float = (end - start).total_seconds()
    else:
        seconds = data["duration"]
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
            raise ValueError(f"duration must be a number of seconds, got {_short(seconds)}")
    if not MIN_DURATION <= seconds <= MAX_DURATION:
        raise ValueError(f"A recording lasts from {MIN_DURATION} s to 24 h ({MAX_DURATION} s), got {seconds:g} s")

    name = data.get("name")
    if name is None or (isinstance(name, str) and not name.strip()):
        name = _default_name(start)
    elif not isinstance(name, str):
        raise ValueError("name must be a text")
    name = " ".join(name.split())
    if len(name) > NAME_MAX:
        raise ValueError(f"name is longer than {NAME_MAX} characters")

    shown = data.get("shown")
    if shown is not None and (not isinstance(shown, str) or not shown.strip() or len(shown) > 100):
        raise ValueError("shown must be the id of a station, like \"local\"")
    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false")

    return {"name": name, "start": _iso(start), "duration": int(round(seconds)),
            "repeat": _check_repeat(data.get("repeat"), start), "screens": _check_screens(data.get("screens")),
            "shown": shown, "enabled": enabled}


def _span(start: datetime, end: datetime) -> str:
    if end.date() == start.date():
        return f"{start:%Y-%m-%d %H:%M} to {end:%H:%M}"
    return f"{start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M}"


def _duration(entry: Entry) -> timedelta:
    return timedelta(seconds=entry["duration"])


def _occurrences(entry: Entry, lower: datetime) -> Iterator[tuple[datetime, datetime]]:
    """Occurrences (start, end) of an entry starting at or after ``lower``, in
    order. Computed in local wall time: the time of day never moves."""
    start = _parse(entry["start"])
    length = _duration(entry)
    repeat = entry.get("repeat")
    if not repeat:
        if start >= lower:
            yield start, start + length
        return
    days = None if repeat["every"] == "day" else set(repeat["days"])
    time_of_day = start.time()
    day = max(start.date(), lower.date())
    while day < date.max:
        if days is None or day.weekday() in days:
            begin = datetime.combine(day, time_of_day)
            if begin >= lower:
                yield begin, begin + length
        day += timedelta(days=1)


def _first_clash(mine: list[tuple[datetime, datetime]],
                 theirs: list[tuple[datetime, datetime]]) -> tuple[datetime, datetime] | None:
    for a_start, a_end in sorted(mine):
        for b_start, b_end in sorted(theirs):
            if a_start < b_end and b_start < a_end:
                return b_start, b_end
    return None


# --- scheduler -----------------------------------------------------------------------------


class Scheduler:
    """Plans recordings on a control room.

    ``room`` needs ``start(shown, exclude)``, ``stop()``, ``set_monitors(id, monitors)``,
    ``session_active()``, ``state()`` and optionally ``notify()``. ``now`` returns the
    local naive time (injectable for tests). ``run_pending()`` does one check; the
    thread started by ``start()`` calls it every ``tick`` seconds.
    """

    call_timeout = 30.0
    """Seconds allowed for quick room calls (state, session_active, set_monitors)."""
    start_timeout = 180.0
    """Seconds allowed for room.start (clock measures and launch on every station)."""
    stop_timeout = 180.0
    """Seconds allowed for room.stop (three tries per station)."""

    def __init__(self, room: Any, path: Path, now: Callable[[], datetime] | None = None, tick: float = 1.0):
        self.room = room
        self.path = Path(path)
        self._now = now or datetime.now
        self.tick = max(float(tick), 0.01)
        self._lock = threading.RLock()
        self._busy = threading.Lock()
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None
        self._entries: dict[str, Entry] = {}
        self._history: list[dict[str, Any]] = []
        self._running: dict[str, Any] | None = None
        self._waiting: dict[str, Any] | None = None
        self._last_error: str | None = None
        self._load()

    # --- life cycle ------------------------------------------------------------------------

    def start(self) -> None:
        """Launch the background thread (once)."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stopped.clear()
            self._thread = threading.Thread(target=self._loop, name="schedule", daemon=True)
            self._thread.start()

    def close(self) -> None:
        """Stop the background thread. A recording in progress keeps going."""
        self._stopped.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=self.tick + 5)

    def _loop(self) -> None:
        while not self._stopped.is_set():
            try:
                self.run_pending()
            except Exception:
                log.exception("Scheduler check")
            self._stopped.wait(self.tick)

    # --- public API ------------------------------------------------------------------------

    def add(self, entry: dict[str, Any]) -> Entry:
        """Plan a recording. Raises ValueError with a clear message if the entry is invalid."""
        now = self._now()
        with self._lock:
            if len(self._entries) >= MAX_ENTRIES:
                raise ValueError(f"Too many scheduled recordings ({MAX_ENTRIES} at most): remove some first")
            fields = _normalize(entry)
            stored: Entry = {"id": self._new_id(), **fields,
                             "active_from": _iso(now - _GRACE), "last_run": None}
            self._check_timing(stored, now, check_start=True)
            self._entries[stored["id"]] = stored
            self._save()
            result = self._public(stored, now)
        log.info("Recording scheduled: %s", result["name"])
        self._notify()
        return result

    def update(self, entry_id: str, changes: dict[str, Any]) -> Entry:
        """Change some fields of an entry. ``None`` removes repeat, screens or shown.

        If the entry is recording now, a new end or duration moves the end of
        the current recording. The start of a running one-time recording cannot
        change."""
        now = self._now()
        if not isinstance(changes, dict):
            raise ValueError("changes must be an object (a dict)")
        with self._lock:
            old = self._get(entry_id)
            merged = {k: old[k] for k in ("name", "start", "duration", "repeat", "screens", "shown", "enabled")}
            if changes.get("end") is not None:
                merged.pop("duration")
            if "name" not in changes and old["name"] == _default_name(_parse(old["start"])):
                merged.pop("name")
            merged.update(changes)
            fields = _normalize(merged)
            stored: Entry = {"id": entry_id, **fields, "active_from": old["active_from"], "last_run": old["last_run"]}

            run = self._running if self._running and self._running["entry_id"] == entry_id else None
            running_one_time = run is not None and not old["repeat"]
            timing = any(stored[k] != old[k] for k in ("start", "duration", "repeat"))
            enabling = stored["enabled"] and not old["enabled"]
            if running_one_time and (stored["start"] != old["start"] or stored["repeat"]):
                raise ValueError("This one-time recording is running: only its end, name or screens can change now")
            if timing or enabling:
                floor = now - _GRACE
                if run is not None:
                    floor = max(floor, _parse(run["start"]) + _duration(stored))
                stored["active_from"] = _iso(floor)
                self._check_timing(stored, now, check_start=not running_one_time)
            if run is not None and stored["duration"] != old["duration"]:
                run["end"] = _iso(_parse(run["start"]) + _duration(stored))
            if self._waiting and self._waiting["entry_id"] == entry_id and (timing or not stored["enabled"]):
                self._waiting = None
            self._entries[entry_id] = stored
            self._save()
            result = self._public(stored, now)
        self._notify()
        return result

    def remove(self, entry_id: str) -> Entry:
        """Delete an entry. A recording it started keeps going until its planned end."""
        now = self._now()
        with self._lock:
            old = self._get(entry_id)
            del self._entries[entry_id]
            if self._waiting and self._waiting["entry_id"] == entry_id:
                self._waiting = None
            self._save()
            result = self._public(old, now)
        self._notify()
        return result

    def list(self) -> list[Entry]:
        """Every entry, the next to start first. Disabled entries come last."""
        now = self._now()
        with self._lock:
            items = [self._public(e, now) for e in self._entries.values()]
        items.sort(key=lambda e: (e["next_start"] is None, e["next_start"] or "", e["name"]))
        return items

    def next_runs(self, limit: int = 5) -> list[dict[str, Any]]:
        """The next occurrences of every enabled entry, repeats expanded, in time order."""
        limit = max(1, min(int(limit), 100))
        now = self._now()
        with self._lock:
            runs = []
            for entry in self._entries.values():
                if not entry["enabled"]:
                    continue
                for count, (start, end) in enumerate(self._upcoming(entry, now)):
                    if count >= limit:
                        break
                    runs.append({"id": entry["id"], "name": entry["name"], "start": _iso(start), "end": _iso(end),
                                 "repeat": entry["repeat"] is not None})
        runs.sort(key=lambda r: (r["start"], r["name"]))
        return runs[:limit]

    def state(self) -> dict[str, Any]:
        """Everything the interface shows."""
        entries = self.list()
        upcoming = self.next_runs(1)
        with self._lock:
            run = self._running
            current = None
            if run is not None:
                current = {"id": run["entry_id"], "name": run["name"], "start": run["start"], "end": run["end"],
                           "started_at": run["started_at"], "session": run["session"],
                           "missing": list(run["missing"]), "notes": list(run["notes"])}
            return {"entries": entries,
                    "running": run["entry_id"] if run else None,
                    "current": current,
                    "waiting": self._waiting["entry_id"] if self._waiting else None,
                    "next": upcoming[0] if upcoming else None,
                    "last_error": self._last_error,
                    "history": [dict(item) for item in reversed(self._history)]}

    # --- the check -------------------------------------------------------------------------

    def run_pending(self) -> None:
        """One check: stop the recording whose end has come, then start the
        occurrence whose start has come. The thread calls it every tick."""
        if not self._busy.acquire(blocking=False):
            return
        try:
            now = self._now()
            changed = self._follow_running(now)
            changed = self._start_due(now) or changed
        finally:
            self._busy.release()
        if changed:
            self._notify()

    def _follow_running(self, now: datetime) -> bool:
        with self._lock:
            run = self._running
        if run is None:
            return False
        if run["session"] is None and run.get("restored"):
            with self._lock:
                self._finish(run, "interrupted", "The application was closed during this recording", now)
            return True
        try:
            session = self._session(self._room_state())
        except Exception as exc:  # noqa: BLE001 - reported in the interface
            with self._lock:
                self._last_error = f"Could not read the control room: {exc}"
            return False

        with self._lock:
            if self._running is not run:
                return False
            end = _parse(run["end"])
            if run["session"] is None:
                # The start did not answer in time: follow the session if it appears.
                if session and session.get("name") != run["before"] and session.get("state") in RECORDING:
                    run["session"] = session.get("name")
                    self._save()
                    return True
                if now >= end:
                    self._finish(run, "failed", "The recording did not start in time", now)
                    return True
                return False
            ours = session is not None and session.get("name") == run["session"]
            if not ours or session.get("state") not in RECORDING:
                if run["stopping"]:
                    self._finish(run, "done", self._summary(run, "Recorded until the planned end"), now)
                elif run.get("restored"):
                    self._finish(run, "interrupted", "The application was closed during this recording", now)
                else:
                    self._finish(run, "stopped_early",
                                 "Stopped before the planned end (by hand or after an error); left as is", now)
                return True
            if now < end or session.get("state") != "recording":
                return False
            run["stopping"] = True

        try:
            self._call(self.stop_timeout, self.room.stop)
        except Exception as exc:  # noqa: BLE001 - reported in the interface, tried again at the next check
            with self._lock:
                run["stop_attempts"] += 1
                message = f"Could not stop the recording {run['name']!r}: {exc}"
                self._last_error = message
                if run["stop_attempts"] >= STOP_ATTEMPTS and self._running is run:
                    self._finish(run, "failed", message + ". Stop it by hand", self._now())
            return True
        with self._lock:
            if self._running is run:
                self._finish(run, "done", self._summary(run, "Recorded until the planned end"), self._now())
        log.info("Scheduled recording stopped: %s", run["name"])
        return True

    def _start_due(self, now: datetime) -> bool:
        with self._lock:
            changed, due = self._plan(now)
            if changed:
                self._save()
        if due is None:
            return changed
        return self._launch(due, now) or changed

    def _plan(self, now: datetime) -> tuple[bool, tuple[datetime, datetime, Entry] | None]:
        """Mark missed occurrences and pick the one to start now (lock held)."""
        changed = False
        due: list[tuple[datetime, datetime, Entry]] = []
        run = self._running
        waiting = self._waiting
        if waiting and not self._entries.get(waiting["entry_id"], {}).get("enabled"):
            self._waiting = waiting = None
        for entry in list(self._entries.values()):
            one_time = not entry["repeat"]
            is_running = run is not None and run["entry_id"] == entry["id"]
            if not entry["enabled"]:
                if one_time and not is_running and _parse(entry["start"]) + _duration(entry) <= now:
                    del self._entries[entry["id"]]
                    self._record(entry, _parse(entry["start"]), "skipped", "This one-time recording was disabled", now)
                    changed = True
                continue
            missed: list[datetime] = []
            for start, end in _occurrences(entry, self._floor(entry)):
                if start > now:
                    break
                waited = waiting is not None and waiting["entry_id"] == entry["id"] and waiting["start"] == _iso(start)
                if waited and (end - now).total_seconds() <= MIN_LEFT:
                    entry["last_run"] = _iso(start)
                    self._waiting = waiting = None
                    self._record(entry, start, "skipped",
                                 "The previous recording was still being finished until the end of this slot", now)
                    changed = True
                    continue
                if not waited and (now >= end or (now - start).total_seconds() > GRACE):
                    missed.append(start)
                    entry["last_run"] = _iso(start)
                    if len(missed) >= MAX_MISSED_SCAN:
                        break
                    continue
                due.append((start, end, entry))
                break
            if missed:
                changed = True
                message = f"Start missed by more than {GRACE:.0f} s (PC off or asleep, or application closed)"
                if len(missed) > 1:
                    message += f": {len(missed)} starts missed, the last on {missed[-1]:%Y-%m-%d %H:%M}"
                self._record(entry, missed[0], "missed", message, now, count=len(missed))
                log.warning("Scheduled recording missed: %s", entry["name"])
            if (one_time and not is_running and entry["id"] in self._entries
                    and next(_occurrences(entry, self._floor(entry)), None) is None):
                del self._entries[entry["id"]]
                changed = True
        if not due:
            return changed, None
        due.sort(key=lambda item: item[0])
        start, end, entry = due[0]
        return changed, (start, end, dict(entry))

    def _launch(self, due: tuple[datetime, datetime, Entry], now: datetime) -> bool:
        start, end, entry = due
        try:
            active = bool(self._call(self.call_timeout, self.room.session_active))
            room_state = self._room_state()
        except Exception as exc:  # noqa: BLE001 - reported in the interface, tried again at the next check
            with self._lock:
                self._last_error = f"Could not read the control room before starting {entry['name']!r}: {exc}"
            return True
        session = self._session(room_state)
        names = self._station_names(room_state)

        if active:
            if session is not None and session.get("state") in FINISHING and (end - now).total_seconds() > MIN_LEFT:
                # The previous session is only being finished: wait for it, then start late.
                with self._lock:
                    waiting = {"entry_id": entry["id"], "start": _iso(start)}
                    is_new = self._waiting is None or {k: self._waiting[k] for k in waiting} != waiting
                    if is_new:
                        self._waiting = waiting | {"since": _iso(now)}
                return is_new
            with self._lock:
                self._waiting = None
                self._handled(entry, start)
                self._record(entry, start, "skipped", "A session is already running", now)
                self._save()
            log.info("Scheduled recording skipped (a session is running): %s", entry["name"])
            return True

        notes: list[str] = []
        late = (now - start).total_seconds()
        if late > GRACE:
            notes.append(f"Started {late:.0f} s late: the previous recording was being finished")
        for station_id, monitors in (entry.get("screens") or {}).items():
            try:
                self._call(self.call_timeout, self.room.set_monitors, station_id, list(monitors))
            except Exception as exc:  # noqa: BLE001 - the recording goes on with the current screens
                notes.append(f"Screens of {names.get(station_id, station_id)} not changed: {exc}")

        run: dict[str, Any] = {
            "entry_id": entry["id"], "name": entry["name"], "start": _iso(start), "end": _iso(end),
            "started_at": None, "session": None, "before": session.get("name") if session else None,
            "missing": [], "notes": notes, "stop_attempts": 0, "stopping": False, "one_time": not entry["repeat"],
        }
        with self._lock:
            self._waiting = None
            current = self._entries.get(entry["id"])
            if current is None or not current["enabled"]:
                return True  # removed or disabled while the screens were being set
            self._running = run
            self._handled(entry, start)
            self._save()
        self._notify()

        missing: list[str] = []
        error: str | None = None
        timed_out = False
        try:
            self._call(self.start_timeout, self.room.start, entry.get("shown"))
        except StationsUnavailable as exc:
            ids = [str(i) for i in (getattr(exc, "ids", None) or [])]
            if not ids:
                error = f"Could not start: {exc}"
            else:
                missing = ids
                try:
                    self._call(self.start_timeout, self.room.start, entry.get("shown"), exclude=ids)
                except _CallTimeout:
                    timed_out = True
                except Exception as again:  # noqa: BLE001 - reported in the interface
                    error = f"Could not start, even without {self._names(ids, names)}: {again}"
        except _CallTimeout:
            timed_out = True
        except Exception as exc:  # noqa: BLE001 - reported in the interface
            error = f"Could not start: {exc}"

        name = None
        if error is None and not timed_out:
            try:
                name = (self._session(self._room_state()) or {}).get("name")
            except Exception:  # noqa: BLE001 - the session is then found at the next check
                name = None
        started = self._now()
        with self._lock:
            run["started_at"] = _iso(started)
            run["missing"] = missing
            if missing:
                run["notes"].append(f"Recorded without {self._names(missing, names)} (unreachable)")
            if self._running is not run:
                return True
            if error is not None:
                self._last_error = f"{entry['name']}: {error}"
                self._finish(run, "failed", error, started)
                log.warning("Scheduled recording failed: %s: %s", entry["name"], error)
            else:
                if timed_out:
                    run["notes"].append("The control room did not answer in time; the session is followed if it starts")
                    self._last_error = f"{entry['name']}: the start did not answer within {self.start_timeout:.0f} s"
                else:
                    run["session"] = name
                    self._last_error = None
                self._save()
                log.info("Scheduled recording started: %s", entry["name"])
        return True

    # --- helpers (lock held unless noted) --------------------------------------------------

    def _get(self, entry_id: str) -> Entry:
        entry = self._entries.get(entry_id) if isinstance(entry_id, str) else None
        if entry is None:
            raise UnknownEntry(f"No scheduled recording has the id {_short(entry_id)}")
        return entry

    def _new_id(self) -> str:
        while True:
            entry_id = secrets.token_hex(4)
            if entry_id not in self._entries:
                return entry_id

    def _floor(self, entry: Entry) -> datetime:
        """Occurrences before this instant are already handled or predate the entry."""
        lower = _parse(entry["active_from"])
        if entry.get("last_run"):
            lower = max(lower, _parse(entry["last_run"]) + _ONE_SECOND)
        return lower

    def _upcoming(self, entry: Entry, now: datetime) -> Iterator[tuple[datetime, datetime]]:
        lower = self._floor(entry)
        waiting = self._waiting
        if waiting and waiting["entry_id"] == entry["id"]:
            lower = max(lower, _parse(waiting["start"]))
        else:
            lower = max(lower, now - _GRACE)
        return _occurrences(entry, lower)

    def _between(self, entry: Entry, low: datetime, high: datetime, now: datetime) -> list[tuple[datetime, datetime]]:
        found = []
        for start, end in _occurrences(entry, max(low, self._floor(entry))):
            if start > high:
                break
            if end > now:
                found.append((start, end))
        return found

    def _check_timing(self, entry: Entry, now: datetime, check_start: bool) -> None:
        start = _parse(entry["start"])
        if not entry["repeat"]:
            if check_start and start < now - _GRACE:
                raise ValueError(f"start {entry['start']} is in the past: a one-time recording must start later")
            if start + _duration(entry) <= now:
                raise ValueError("This recording would already be over")
        if entry["enabled"]:
            self._check_overlap(entry, now)

    def _check_overlap(self, candidate: Entry, now: datetime) -> None:
        """Only one recording at a time: refuse an entry whose occurrences meet
        those of another enabled entry or the recording running now.

        Both patterns repeat every 7 days at most, so comparing them over nine
        days after both have begun is enough."""
        run = self._running
        own_run: list[tuple[datetime, datetime]] = []
        if run is not None and run["entry_id"] == candidate["id"]:
            run_start = _parse(run["start"])
            own_run.append((run_start, run_start + _duration(candidate)))
        elif run is not None:
            run_start, run_end = _parse(run["start"]), _parse(run["end"])
            if run_end > now:
                mine = self._between(candidate, run_start - timedelta(days=1), run_end, now)
                if _first_clash(mine, [(run_start, run_end)]):
                    raise ValueError(f"Overlaps with the recording running now, {run['name']!r}, "
                                     f"until {run_end:%Y-%m-%d %H:%M}: only one recording can run at a time")
        candidate_start = _parse(candidate["start"])
        for other in self._entries.values():
            if not other["enabled"] or other["id"] == candidate["id"]:
                continue
            begin = max(now, candidate_start, _parse(other["start"]), self._floor(candidate), self._floor(other))
            low, high = begin - timedelta(days=2), begin + timedelta(days=9)
            clash = _first_clash(self._between(candidate, low, high, now) + own_run,
                                 self._between(other, low, high, now))
            if clash:
                raise ValueError(f"Overlaps with {other['name']!r} ({_span(*clash)}): "
                                 "only one recording can run at a time")

    def _public(self, entry: Entry, now: datetime) -> Entry:
        start = _parse(entry["start"])
        upcoming = next(self._upcoming(entry, now), None) if entry["enabled"] else None
        running = self._running is not None and self._running["entry_id"] == entry["id"]
        return {"id": entry["id"], "name": entry["name"], "start": entry["start"],
                "end": _iso(start + _duration(entry)), "duration": entry["duration"],
                "repeat": json.loads(json.dumps(entry["repeat"])) if entry["repeat"] else None,
                "screens": {k: list(v) for k, v in entry["screens"].items()} if entry["screens"] else None,
                "shown": entry["shown"], "enabled": entry["enabled"],
                "next_start": _iso(upcoming[0]) if upcoming else None,
                "next_end": _iso(upcoming[1]) if upcoming else None,
                "last_run": entry["last_run"], "running": running}

    def _handled(self, entry: Entry, start: datetime) -> None:
        stored = self._entries.get(entry["id"])
        if stored is not None and (not stored["last_run"] or _parse(stored["last_run"]) < start):
            stored["last_run"] = _iso(start)
        if stored is not None and not stored["repeat"] and (self._running is None
                                                            or self._running["entry_id"] != stored["id"]):
            # A one-time entry that will not run is removed now; one that runs is removed at its end.
            del self._entries[stored["id"]]

    def _record(self, entry: Entry, start: datetime, status: str, message: str, now: datetime,
                **extra: Any) -> None:
        item = {"entry_id": entry["id"], "name": entry["name"], "start": _iso(start),
                "end": _iso(start + _duration(entry)), "status": status, "message": message, "at": _iso(now)}
        item.update(extra)
        self._history.append(item)
        del self._history[:-HISTORY_SIZE]

    def _finish(self, run: dict[str, Any], status: str, message: str, now: datetime) -> None:
        self._history.append({"entry_id": run["entry_id"], "name": run["name"], "start": run["start"],
                              "end": run["end"], "status": status, "message": message, "at": _iso(now),
                              "session": run["session"], "started_at": run["started_at"],
                              "missing": list(run["missing"])})
        del self._history[:-HISTORY_SIZE]
        if run.get("one_time"):
            self._entries.pop(run["entry_id"], None)
        self._running = None
        self._save()

    @staticmethod
    def _summary(run: dict[str, Any], first: str) -> str:
        return ". ".join([first, *run["notes"]])

    @staticmethod
    def _session(room_state: Any) -> dict[str, Any] | None:
        session = room_state.get("session") if isinstance(room_state, dict) else None
        return session if isinstance(session, dict) else None

    @staticmethod
    def _station_names(room_state: Any) -> dict[str, str]:
        stations = room_state.get("stations") if isinstance(room_state, dict) else None
        return {str(s.get("id")): str(s.get("name") or s.get("id"))
                for s in stations or [] if isinstance(s, dict) and s.get("id") is not None}

    @staticmethod
    def _names(ids: list[str], names: dict[str, str]) -> str:
        return ", ".join(names.get(i, i) for i in ids)

    # --- room calls (lock not held) --------------------------------------------------------

    def _room_state(self) -> dict[str, Any]:
        state = self._call(self.call_timeout, self.room.state)
        return state if isinstance(state, dict) else {}

    @staticmethod
    def _call(timeout: float, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run a room call in a helper thread so a stuck call cannot block the scheduler."""
        box: dict[str, Any] = {}

        def target() -> None:
            try:
                box["value"] = fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - raised again in the caller's thread
                box["error"] = exc

        helper = threading.Thread(target=target, name="schedule-call", daemon=True)
        helper.start()
        helper.join(timeout)
        if helper.is_alive():
            raise _CallTimeout(f"{getattr(fn, '__name__', 'call')} did not answer within {timeout:.0f} s")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _notify(self) -> None:
        notify = getattr(self.room, "notify", None)
        if callable(notify):
            try:
                notify()
            except Exception:
                log.exception("room.notify")

    # --- file ------------------------------------------------------------------------------

    def _save(self) -> None:
        data = {"version": FILE_VERSION, "entries": list(self._entries.values()), "history": self._history,
                "running": self._running}
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except (OSError, TypeError, ValueError) as exc:
            log.exception("Saving the schedule")
            self._last_error = f"Could not save the schedule: {exc}"

    def _load(self) -> None:
        now = self._now()
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return
        except OSError as exc:
            self._last_error = f"Could not read {self.path.name}: {exc}"
            return
        try:
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("entries", []), list):
                raise ValueError("not a schedule")
        except ValueError:
            self._set_aside()
            return

        dropped = 0
        for item in data.get("entries", []):
            try:
                entry = self._restore_entry(item, now)
            except (ValueError, TypeError, KeyError):
                dropped += 1
                continue
            if entry["id"] in self._entries or len(self._entries) >= MAX_ENTRIES:
                dropped += 1
                continue
            self._entries[entry["id"]] = entry
        history = data.get("history")
        if isinstance(history, list):
            self._history = [h for h in history if isinstance(h, dict) and isinstance(h.get("status"), str)]
            del self._history[:-HISTORY_SIZE]
        self._running = self._restore_run(data.get("running"))
        if dropped:
            self._last_error = f"{dropped} scheduled recording(s) in {self.path.name} were invalid and ignored"
            log.warning(self._last_error)

    def _set_aside(self) -> None:
        bad = self.path.with_name(self.path.name + ".bad")
        try:
            self.path.replace(bad)
            where = f"; it was renamed {bad.name}"
        except OSError:
            where = ""
        self._last_error = f"The schedule file {self.path.name} could not be read{where}. The schedule starts empty"
        log.warning(self._last_error)

    @staticmethod
    def _restore_entry(item: Any, now: datetime) -> Entry:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not _ID.fullmatch(item["id"]):
            raise ValueError("bad entry")
        fields = {k: item[k] for k in EDITABLE if k in item}
        if fields.get("duration") is not None:
            fields.pop("end", None)
        entry: Entry = {"id": item["id"], **_normalize(fields)}
        active_from = item.get("active_from")
        entry["active_from"] = _iso(parse_time(active_from, "active_from") if active_from else now - _GRACE)
        last_run = item.get("last_run")
        entry["last_run"] = _iso(parse_time(last_run, "last_run")) if last_run else None
        return entry

    @staticmethod
    def _restore_run(item: Any) -> dict[str, Any] | None:
        """A run saved before the application closed. It is checked at the first
        tick: kept if its session still records, else noted as interrupted."""
        if not isinstance(item, dict):
            return None
        try:
            run = {"entry_id": str(item["entry_id"]), "name": str(item["name"]),
                   "start": _iso(parse_time(item["start"], "start")), "end": _iso(parse_time(item["end"], "end")),
                   "started_at": item.get("started_at") if isinstance(item.get("started_at"), str) else None,
                   "session": item.get("session") if isinstance(item.get("session"), str) else None,
                   "before": None, "missing": [str(i) for i in item.get("missing") or []],
                   "notes": [str(n) for n in item.get("notes") or []], "stop_attempts": 0,
                   "stopping": bool(item.get("stopping")), "one_time": bool(item.get("one_time")),
                   "restored": True}
        except (KeyError, TypeError, ValueError):
            return None
        return run
