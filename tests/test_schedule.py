"""Recording scheduler (schedule.py) with a fake control room and a fake clock.

Time only moves when a test moves it, and each check is one call to
``run_pending()``: no sleeping.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta

import pytest

from syncscreen.control import StationsUnavailable
from syncscreen.schedule import MAX_ENTRIES, Scheduler, UnknownEntry

MONDAY = datetime(2026, 12, 7, 8, 0)  # Monday 7 December 2026, 08:00


class Clock:
    def __init__(self, moment: datetime):
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment

    def set(self, text: str) -> None:
        self.moment = datetime.fromisoformat(text)


class FakeRoom:
    """The parts of ControlRoom the scheduler uses."""

    ACTIVE = ("starting", "recording", "stopping", "downloading", "assembling")

    def __init__(self):
        self.session: dict | None = None
        self.calls: list[tuple] = []
        self.unreachable: list[str] = []  # stations that fail unless excluded
        self.errors: list[Exception] = []  # raised by the next start calls, in order
        self.monitor_error: str | None = None
        self.slow_assembly = False  # after stop, the session stays "assembling" until finish()
        self.gate: threading.Event | None = None  # start waits for it
        self.started = threading.Event()
        self.count = 0
        self.notified = 0

    def state(self) -> dict:
        return {"session": dict(self.session) if self.session else None,
                "stations": [{"id": "local", "name": "PC-1"}, {"id": "pc2", "name": "PC-2"},
                             {"id": "pc3", "name": "PC-3"}]}

    def session_active(self) -> bool:
        return bool(self.session and self.session["state"] in self.ACTIVE)

    def set_monitors(self, station_id: str, monitors: list[int]) -> dict:
        self.calls.append(("monitors", station_id, monitors))
        if self.monitor_error:
            raise RuntimeError(self.monitor_error)
        return self.state()

    def start(self, shown: str | None = None, exclude: list[str] | None = None) -> dict:
        self.calls.append(("start", shown, exclude))
        if self.gate is not None:
            self.gate.wait(5)
        if self.errors:
            raise self.errors.pop(0)
        if self.session_active():
            raise RuntimeError("A session is already running")
        missing = [i for i in self.unreachable if i not in (exclude or [])]
        if missing:
            raise StationsUnavailable("PC-2: unreachable", missing)
        self.count += 1
        self.session = {"name": f"session_{self.count}", "state": "recording"}
        self.started.set()
        return self.state()

    def stop(self) -> dict:
        self.calls.append(("stop",))
        if not self.session or self.session["state"] != "recording":
            raise RuntimeError("No recording in progress")
        self.session["state"] = "assembling" if self.slow_assembly else "done"
        return self.state()

    def finish(self) -> None:
        self.session["state"] = "done"

    def notify(self) -> None:
        self.notified += 1

    def starts(self) -> list[tuple]:
        return [c for c in self.calls if c[0] == "start"]

    def stops(self) -> list[tuple]:
        return [c for c in self.calls if c[0] == "stop"]


@pytest.fixture
def clock() -> Clock:
    return Clock(MONDAY)


@pytest.fixture
def room() -> FakeRoom:
    return FakeRoom()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "schedule.json"


@pytest.fixture
def sched(room, path, clock) -> Scheduler:
    return Scheduler(room, path, now=clock)


def at(scheduler: Scheduler, clock: Clock, text: str) -> None:
    clock.set(text)
    scheduler.run_pending()


# --- one-time recordings ---------------------------------------------------------------------


def test_one_time_recording_starts_and_stops(sched, room, clock):
    entry = sched.add({"name": "Essai", "start": "2026-12-07T09:00", "duration": 600, "shown": "pc2"})
    assert len(entry["id"]) == 8
    assert (entry["next_start"], entry["next_end"]) == ("2026-12-07T09:00:00", "2026-12-07T09:10:00")

    at(sched, clock, "2026-12-07T08:59:59")
    assert room.starts() == []
    at(sched, clock, "2026-12-07T09:00:02")
    assert room.starts() == [("start", "pc2", None)]
    state = sched.state()
    assert state["running"] == entry["id"]
    assert state["current"]["session"] == "session_1"
    assert state["last_error"] is None

    at(sched, clock, "2026-12-07T09:09:59")
    assert room.stops() == []
    at(sched, clock, "2026-12-07T09:10:00")
    assert len(room.stops()) == 1
    state = sched.state()
    assert state["running"] is None
    assert state["entries"] == []
    assert state["history"][0]["status"] == "done"
    assert state["history"][0]["session"] == "session_1"
    assert state["history"][0]["started_at"] == "2026-12-07T09:00:02"


def test_end_or_duration(sched):
    a = sched.add({"start": "2026-12-07T09:00", "end": "2026-12-07T09:30"})
    assert a["duration"] == 1800
    assert a["end"] == "2026-12-07T09:30:00"
    assert a["name"] == "2026-12-07 09:00"
    b = sched.add({"start": "2026-12-07 10:00:30", "duration": 89.6, "name": "  Vol   de nuit "})
    assert b["duration"] == 90
    assert b["end"] == "2026-12-07T10:02:00"
    assert b["name"] == "Vol de nuit"
    c = sched.add({"start": datetime(2026, 12, 7, 11, 0), "duration": 24 * 3600})
    assert c["end"] == "2026-12-08T11:00:00"


@pytest.mark.parametrize(("entry", "words"), [
    ({"start": "2026-12-07T09:00"}, "an end .* or a duration"),
    ({"start": "2026-12-07T09:00", "end": "2026-12-07T09:30", "duration": 60}, "not both"),
    ({"start": "2026-12-07T09:00", "end": "2026-12-07T08:30"}, "after start"),
    ({"start": "2026-12-07T09:00", "duration": 5}, "from 10 s"),
    ({"start": "2026-12-07T09:00", "duration": 86401}, "24 h"),
    ({"start": "2026-12-07T09:00", "duration": "600"}, "number of seconds"),
    ({"start": "2026-12-07T09:00", "duration": True}, "number of seconds"),
    ({"start": "2026-12-07T09:00", "duration": float("nan")}, "number of seconds"),
    ({"start": "07/12/2026 09:00", "duration": 60}, "like 2026-12-07T09:00"),
    ({"start": "2026-12-07", "duration": 60}, "like 2026-12-07T09:00"),
    ({"start": "2026-12-07T09:00+01:00", "duration": 60}, "like 2026-12-07T09:00"),
    ({"start": "2026-02-30T09:00", "duration": 60}, "not a valid date"),
    ({"duration": 60}, "start is required"),
    ({"start": "2026-12-07T09:00", "duration": 60, "color": "red"}, "Unknown key"),
    ({"start": "2026-12-07T09:00", "duration": 60, "id": "abcd1234"}, "Unknown key"),
    ({"start": "2026-12-07T09:00", "duration": 60, "repeat": {"every": "month"}}, "repeat.every"),
    ({"start": "2026-12-07T09:00", "duration": 60, "repeat": {"every": "week", "days": [7]}}, "repeat.days"),
    ({"start": "2026-12-07T09:00", "duration": 60, "repeat": {"every": "week", "days": []}}, "repeat.days"),
    ({"start": "2026-12-07T09:00", "duration": 60, "repeat": {"every": "day", "days": [1]}}, "only used"),
    ({"start": "2026-12-07T09:00", "duration": 60, "repeat": {"every": "day", "until": "x"}}, "Unknown repeat"),
    ({"start": "2026-12-07T09:00", "duration": 60, "screens": {"pc2": []}}, "screens"),
    ({"start": "2026-12-07T09:00", "duration": 60, "screens": {"pc2": [-1]}}, "screens"),
    ({"start": "2026-12-07T09:00", "duration": 60, "screens": [1]}, "screens"),
    ({"start": "2026-12-07T09:00", "duration": 60, "shown": 3}, "shown"),
    ({"start": "2026-12-07T09:00", "duration": 60, "enabled": "yes"}, "enabled"),
    ({"start": "2026-12-07T09:00", "duration": 60, "name": "x" * 81}, "name"),
    ("not a dict", "object"),
])
def test_invalid_entries_are_refused(sched, entry, words):
    with pytest.raises(ValueError, match=words):
        sched.add(entry)
    assert sched.list() == []


def test_past_start_refused_for_one_time_only(sched, room, clock):
    with pytest.raises(ValueError, match="in the past"):
        sched.add({"start": "2026-12-07T07:58:59", "duration": 600})
    # Within the 60 s grace: accepted, starts at the next check.
    sched.add({"start": "2026-12-07T07:59:30", "duration": 600})
    sched.run_pending()
    assert len(room.starts()) == 1
    # A repeating entry may begin in the past: only coming occurrences count.
    daily = sched.add({"start": "2026-11-01T18:00", "duration": 600, "repeat": {"every": "day"}})
    assert daily["next_start"] == "2026-12-07T18:00:00"
    sched.run_pending()
    assert [h for h in sched.state()["history"] if h["status"] == "missed"] == []


# --- repeats ---------------------------------------------------------------------------------


def test_daily_repeat(sched, room, clock):
    entry = sched.add({"name": "Matin", "start": "2026-12-07T09:00", "duration": 3600, "repeat": {"every": "day"}})
    for day in ("07", "08"):
        at(sched, clock, f"2026-12-{day}T09:00:00")
        at(sched, clock, f"2026-12-{day}T10:00:00")
    assert len(room.starts()) == 2
    assert len(room.stops()) == 2
    [stored] = sched.list()
    assert stored["id"] == entry["id"]
    assert stored["last_run"] == "2026-12-08T09:00:00"
    assert stored["next_start"] == "2026-12-09T09:00:00"
    assert [h["status"] for h in sched.state()["history"]] == ["done", "done"]


def test_weekly_repeat(sched, room, clock):
    entry = sched.add({"start": "2026-12-07T14:00", "duration": 1800, "repeat": {"every": "week", "days": [2, 0, 2]}})
    assert entry["repeat"] == {"every": "week", "days": [0, 2]}
    assert [r["start"] for r in sched.next_runs(4)] == [
        "2026-12-07T14:00:00", "2026-12-09T14:00:00", "2026-12-14T14:00:00", "2026-12-16T14:00:00"]

    at(sched, clock, "2026-12-08T14:00:00")  # Tuesday: nothing (Monday's start was missed)
    assert room.starts() == []
    at(sched, clock, "2026-12-09T14:00:10")  # Wednesday
    assert len(room.starts()) == 1

    # Without days, the weekday of the start is used.
    thursday = sched.add({"start": "2026-12-10T08:00", "duration": 60, "repeat": {"every": "week"}})
    assert thursday["repeat"] == {"every": "week", "days": [3]}


def test_next_runs_expands_repeats(sched):
    sched.add({"name": "Daily", "start": "2026-12-07T18:00", "duration": 600, "repeat": {"every": "day"}})
    sched.add({"name": "Once", "start": "2026-12-08T12:00", "duration": 600})
    sched.add({"name": "Off", "start": "2026-12-07T20:00", "duration": 60, "enabled": False})
    runs = sched.next_runs(4)
    assert [(r["name"], r["start"], r["end"]) for r in runs] == [
        ("Daily", "2026-12-07T18:00:00", "2026-12-07T18:10:00"),
        ("Once", "2026-12-08T12:00:00", "2026-12-08T12:10:00"),
        ("Daily", "2026-12-08T18:00:00", "2026-12-08T18:10:00"),
        ("Daily", "2026-12-09T18:00:00", "2026-12-09T18:10:00")]
    assert len(sched.next_runs(50)) == 50  # capped at the limit
    assert sched.state()["next"]["name"] == "Daily"
    assert [e["name"] for e in sched.list()] == ["Daily", "Once", "Off"]  # disabled last
    assert sched.list()[2]["next_start"] is None


# --- overlaps --------------------------------------------------------------------------------


def test_overlap_refused(sched):
    sched.add({"name": "A", "start": "2026-12-07T09:00", "end": "2026-12-07T10:00"})
    with pytest.raises(ValueError, match="Overlaps with 'A'"):
        sched.add({"start": "2026-12-07T09:30", "duration": 3600})
    sched.add({"name": "B", "start": "2026-12-07T10:00", "duration": 3600})  # end to start is allowed

    daily = sched.add({"name": "Daily", "start": "2026-12-08T07:00", "duration": 1800, "repeat": {"every": "day"}})
    with pytest.raises(ValueError, match="Overlaps with 'Daily'"):
        sched.add({"start": "2026-12-20T07:15", "duration": 600})
    with pytest.raises(ValueError, match="Overlaps with 'Daily'"):
        sched.add({"start": "2027-01-04T06:50", "duration": 1200, "repeat": {"every": "week", "days": [0]}})

    # A disabled entry does not count, until it is enabled again.
    off = sched.add({"start": "2026-12-20T07:15", "duration": 600, "enabled": False})
    with pytest.raises(ValueError, match="Overlaps with 'Daily'"):
        sched.update(off["id"], {"enabled": True})
    sched.update(daily["id"], {"start": "2026-12-08T06:00"})
    assert sched.update(off["id"], {"enabled": True})["enabled"] is True


def test_overlap_with_running_recording(sched, room, clock):
    first = sched.add({"name": "Now", "start": "2026-12-07T09:00", "duration": 3600})
    at(sched, clock, "2026-12-07T09:00:00")
    sched.remove(first["id"])  # the recording keeps going until its planned end
    with pytest.raises(ValueError, match="running now"):
        sched.add({"start": "2026-12-07T09:30", "duration": 600})
    at(sched, clock, "2026-12-07T10:00:00")
    assert len(room.stops()) == 1


# --- what happens at a start -----------------------------------------------------------------


def test_missed_start_is_skipped(sched, room, clock):
    entry = sched.add({"start": "2026-12-07T09:00", "duration": 600})
    at(sched, clock, "2026-12-07T09:01:01")
    assert room.starts() == []
    state = sched.state()
    assert state["entries"] == []
    assert state["history"][0]["status"] == "missed"
    assert state["history"][0]["entry_id"] == entry["id"]


def test_pc_off_for_days(path, room, clock):
    first = Scheduler(room, path, now=clock)
    first.add({"name": "Daily", "start": "2026-12-07T09:00", "duration": 600, "repeat": {"every": "day"}})
    first.add({"name": "Once", "start": "2026-12-08T15:00", "duration": 600})
    first.close()

    clock.set("2026-12-10T12:00:00")
    second = Scheduler(room, path, now=clock)
    second.run_pending()
    assert room.starts() == []
    missed = {h["name"]: h for h in second.state()["history"]}
    assert missed["Daily"]["status"] == "missed"
    assert missed["Daily"]["count"] == 4  # 7, 8, 9 and 10 December
    assert missed["Once"]["status"] == "missed"
    assert [(e["name"], e["next_start"]) for e in second.list()] == [("Daily", "2026-12-11T09:00:00")]


def test_session_already_running_is_skipped(sched, room, clock):
    room.session = {"name": "manual", "state": "recording"}
    sched.add({"start": "2026-12-07T09:00", "duration": 600})
    at(sched, clock, "2026-12-07T09:00:00")
    assert room.starts() == []
    history = sched.state()["history"]
    assert history[0]["status"] == "skipped"
    assert "already running" in history[0]["message"]
    assert sched.list() == []
    at(sched, clock, "2026-12-07T09:10:00")
    assert room.stops() == []  # the manual session is left alone


def test_waits_for_the_previous_video_then_starts_late(sched, room, clock):
    room.slow_assembly = True
    sched.add({"name": "A", "start": "2026-12-07T09:00", "duration": 3600})
    b = sched.add({"name": "B", "start": "2026-12-07T10:00", "duration": 3600, "repeat": {"every": "day"}})
    at(sched, clock, "2026-12-07T09:00:00")
    at(sched, clock, "2026-12-07T10:00:00")
    assert (len(room.starts()), len(room.stops())) == (1, 1)
    assert sched.state()["waiting"] == b["id"]
    at(sched, clock, "2026-12-07T10:03:00")  # past the grace, still waiting
    assert len(room.starts()) == 1
    assert sched.list()[0]["next_start"] == "2026-12-07T10:00:00"

    room.finish()
    at(sched, clock, "2026-12-07T10:04:00")
    assert len(room.starts()) == 2
    state = sched.state()
    assert state["running"] == b["id"]
    assert state["waiting"] is None
    assert state["current"]["end"] == "2026-12-07T11:00:00"  # the planned end is kept
    assert "late" in state["current"]["notes"][0]


def test_busy_room_until_the_end_skips(sched, room, clock):
    room.session = {"name": "manual", "state": "assembling"}
    sched.add({"start": "2026-12-07T09:00", "duration": 60})
    at(sched, clock, "2026-12-07T09:00:00")
    assert sched.state()["waiting"] is not None
    at(sched, clock, "2026-12-07T09:00:56")
    assert room.starts() == []
    state = sched.state()
    assert state["waiting"] is None
    assert state["history"][0]["status"] == "skipped"
    assert state["entries"] == []


def test_screens_applied_before_start(sched, room, clock):
    sched.add({"start": "2026-12-07T09:00", "duration": 600, "shown": "pc2",
               "screens": {"local": [2], "pc2": [1, 2, 1]}})
    at(sched, clock, "2026-12-07T09:00:00")
    assert room.calls == [("monitors", "local", [2]), ("monitors", "pc2", [1, 2]), ("start", "pc2", None)]


def test_screen_error_does_not_block_the_recording(sched, room, clock):
    room.monitor_error = "PC-2 offline"
    sched.add({"start": "2026-12-07T09:00", "duration": 600, "screens": {"pc2": [1]}})
    at(sched, clock, "2026-12-07T09:00:00")
    assert len(room.starts()) == 1
    assert "Screens of PC-2 not changed" in sched.state()["current"]["notes"][0]


def test_unavailable_stations_retry_without_them(sched, room, clock):
    room.unreachable = ["pc2"]
    sched.add({"start": "2026-12-07T09:00", "duration": 600, "shown": "pc3"})
    at(sched, clock, "2026-12-07T09:00:00")
    assert room.starts() == [("start", "pc3", None), ("start", "pc3", ["pc2"])]
    current = sched.state()["current"]
    assert current["missing"] == ["pc2"]
    assert any("PC-2" in note for note in current["notes"])
    at(sched, clock, "2026-12-07T09:10:00")
    done = sched.state()["history"][0]
    assert done["status"] == "done"
    assert done["missing"] == ["pc2"]
    assert "Recorded without PC-2" in done["message"]


def test_failed_retry_is_reported(sched, room, clock):
    room.errors = [StationsUnavailable("PC-2: unreachable", ["pc2"]), RuntimeError("disk full")]
    sched.add({"name": "Labo", "start": "2026-12-07T09:00", "duration": 600})
    at(sched, clock, "2026-12-07T09:00:00")
    state = sched.state()
    assert len(room.starts()) == 2
    assert state["running"] is None
    assert state["history"][0]["status"] == "failed"
    assert "disk full" in state["last_error"]
    assert state["entries"] == []


def test_local_station_failure_is_not_retried(sched, room, clock):
    room.errors = [StationsUnavailable("PC-1: no capture", [])]
    sched.add({"start": "2026-12-07T09:00", "duration": 600})
    at(sched, clock, "2026-12-07T09:00:00")
    assert len(room.starts()) == 1
    assert sched.state()["history"][0]["status"] == "failed"


# --- what happens at the end -----------------------------------------------------------------


def test_manual_stop_is_not_overridden(sched, room, clock):
    sched.add({"start": "2026-12-07T09:00", "duration": 600})
    at(sched, clock, "2026-12-07T09:00:00")
    room.stop()  # the user stops by hand...
    room.start()  # ...and starts a session of their own
    room.calls.clear()
    at(sched, clock, "2026-12-07T09:10:00")
    assert room.stops() == []
    assert room.session == {"name": "session_2", "state": "recording"}
    history = sched.state()["history"]
    assert history[0]["status"] == "stopped_early"
    assert sched.state()["running"] is None


def test_update_running_entry_moves_its_end(sched, room, clock):
    entry = sched.add({"start": "2026-12-07T09:00", "duration": 600})
    at(sched, clock, "2026-12-07T09:00:00")
    assert sched.update(entry["id"], {"duration": 1200})["running"] is True
    assert sched.state()["current"]["end"] == "2026-12-07T09:20:00"
    with pytest.raises(ValueError, match="running"):
        sched.update(entry["id"], {"start": "2026-12-07T09:30"})
    at(sched, clock, "2026-12-07T09:10:00")
    assert room.stops() == []
    at(sched, clock, "2026-12-07T09:20:00")
    assert len(room.stops()) == 1


def test_start_timeout_then_session_is_followed(sched, room, clock):
    sched.start_timeout = 0.05
    room.gate = threading.Event()
    entry = sched.add({"start": "2026-12-07T09:00", "duration": 600})
    at(sched, clock, "2026-12-07T09:00:00")
    state = sched.state()
    assert state["running"] == entry["id"]
    assert state["current"]["session"] is None
    assert "did not answer" in state["last_error"]

    room.gate.set()  # the start finally answers
    assert room.started.wait(5)
    at(sched, clock, "2026-12-07T09:00:05")
    assert sched.state()["current"]["session"] == "session_1"
    at(sched, clock, "2026-12-07T09:10:00")
    assert len(room.stops()) == 1
    assert sched.state()["history"][0]["status"] == "done"


# --- daylight saving time --------------------------------------------------------------------


def test_repeated_autumn_hour_runs_once(sched, room, clock):
    sched.add({"start": "2026-12-08T01:30", "duration": 600, "repeat": {"every": "day"}})
    at(sched, clock, "2026-12-08T01:30:00")
    at(sched, clock, "2026-12-08T01:40:00")
    at(sched, clock, "2026-12-08T01:00:00")  # the clock goes back one hour
    at(sched, clock, "2026-12-08T01:30:00")
    at(sched, clock, "2026-12-08T01:40:00")
    assert len(room.starts()) == 1
    assert sched.list()[0]["next_start"] == "2026-12-09T01:30:00"


def test_start_in_skipped_spring_hour_is_missed(sched, room, clock):
    sched.add({"start": "2026-12-08T02:30", "duration": 600, "repeat": {"every": "day"}})
    at(sched, clock, "2026-12-08T01:59:59")
    at(sched, clock, "2026-12-08T03:00:00")  # the clock jumps from 02:00 to 03:00
    assert room.starts() == []
    assert sched.state()["history"][0]["status"] == "missed"
    at(sched, clock, "2026-12-09T02:30:00")
    assert len(room.starts()) == 1


# --- editing ---------------------------------------------------------------------------------


def test_update_and_remove(sched):
    entry = sched.add({"start": "2026-12-07T09:00", "duration": 600})
    moved = sched.update(entry["id"], {"start": "2026-12-07T11:00"})
    assert moved["name"] == "2026-12-07 11:00"  # a default name follows the start
    assert moved["end"] == "2026-12-07T11:10:00"
    longer = sched.update(entry["id"], {"end": "2026-12-07T12:00", "name": "Long"})
    assert longer["duration"] == 3600
    daily = sched.update(entry["id"], {"repeat": {"every": "day"}, "screens": {"local": [2]}})
    assert daily["repeat"] == {"every": "day"}
    assert daily["screens"] == {"local": [2]}
    plain = sched.update(entry["id"], {"screens": None, "repeat": None})
    assert (plain["screens"], plain["repeat"], plain["name"]) == (None, None, "Long")

    sched.add({"name": "Other", "start": "2026-12-07T13:00", "duration": 600})
    before = sched.list()
    with pytest.raises(ValueError, match="Overlaps with 'Other'"):
        sched.update(entry["id"], {"start": "2026-12-07T12:55"})
    with pytest.raises(ValueError, match="Unknown key"):
        sched.update(entry["id"], {"next_start": "2026-12-07T12:00"})
    with pytest.raises(ValueError, match="not both"):
        sched.update(entry["id"], {"end": "2026-12-07T12:30", "duration": 60})
    with pytest.raises(ValueError, match="in the past"):
        sched.update(entry["id"], {"start": "2026-12-07T07:00"})
    assert sched.list() == before

    with pytest.raises(UnknownEntry):
        sched.update("nope", {"name": "x"})
    with pytest.raises(ValueError, match="No scheduled recording"):
        sched.remove("nope")
    assert sched.remove(entry["id"])["id"] == entry["id"]
    assert [e["name"] for e in sched.list()] == ["Other"]


def test_disabled_one_time_is_dropped_after_its_time(sched, room, clock):
    entry = sched.add({"start": "2026-12-07T09:00", "duration": 600, "enabled": False})
    at(sched, clock, "2026-12-07T09:00:00")
    assert room.starts() == []
    assert sched.list()[0]["id"] == entry["id"]
    at(sched, clock, "2026-12-07T09:10:00")
    assert sched.list() == []
    assert sched.state()["history"][0]["status"] == "skipped"


def test_too_many_entries(sched):
    for i in range(MAX_ENTRIES):
        sched.add({"start": (MONDAY + timedelta(hours=1 + i)).isoformat(), "duration": 600})
    with pytest.raises(ValueError, match="Too many"):
        sched.add({"start": "2027-06-01T09:00", "duration": 600})


def test_room_is_notified(sched, room, clock):
    entry = sched.add({"start": "2026-12-07T09:00", "duration": 600})
    sched.update(entry["id"], {"name": "Renamed"})
    assert room.notified == 2
    at(sched, clock, "2026-12-07T09:00:00")
    assert room.notified >= 3
    seen = room.notified
    at(sched, clock, "2026-12-07T09:05:00")  # nothing changes
    assert room.notified == seen


# --- file ------------------------------------------------------------------------------------


def test_persistence_reload(path, room, clock):
    first = Scheduler(room, path, now=clock)
    first.add({"name": "Labo", "start": "2026-12-07T09:00", "duration": 600,
               "screens": {"local": [1], "pc2": [2, 1]}, "shown": "pc2"})
    first.add({"start": "2026-12-08T09:00", "duration": 60, "repeat": {"every": "week", "days": [1, 3]},
               "enabled": False})
    assert not path.with_name("schedule.json.tmp").exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert len(data["entries"]) == 2

    second = Scheduler(room, path, now=clock)
    assert second.list() == first.list()
    assert second.state()["last_error"] is None


def test_missing_file_is_an_empty_schedule(path, room, clock):
    scheduler = Scheduler(room, path, now=clock)
    assert scheduler.list() == []
    assert scheduler.state()["last_error"] is None
    assert not path.exists()


@pytest.mark.parametrize("content", [b"{not json", b"\xff\xfe\x00", b"[]", b'{"entries": 5}'])
def test_corrupt_file_is_set_aside(path, room, clock, content):
    path.write_bytes(content)
    scheduler = Scheduler(room, path, now=clock)
    assert scheduler.list() == []
    assert "could not be read" in scheduler.state()["last_error"]
    assert path.with_name("schedule.json.bad").read_bytes() == content
    scheduler.add({"start": "2026-12-07T09:00", "duration": 600})
    assert len(Scheduler(room, path, now=clock).list()) == 1


def test_invalid_entries_in_file_are_dropped(path, room, clock):
    good = {"id": "a1b2c3d4", "name": "Good", "start": "2026-12-07T09:00:00", "duration": 600}
    path.write_text(json.dumps({"version": 1, "entries": [
        good, {"id": "BAD!", "start": "2026-12-07T10:00:00", "duration": 600},
        {"id": "e5f6a7b8", "start": "tomorrow", "duration": 600}, "junk"]}), encoding="utf-8")
    scheduler = Scheduler(room, path, now=clock)
    assert [e["name"] for e in scheduler.list()] == ["Good"]
    assert "3 scheduled recording(s)" in scheduler.state()["last_error"]


def test_restart_during_a_recording(path, room, clock):
    first = Scheduler(room, path, now=clock)
    first.add({"name": "Same room", "start": "2026-12-07T09:00", "duration": 600})
    at(first, clock, "2026-12-07T09:00:00")
    # A new scheduler on the same room follows the session and stops it at the end.
    second = Scheduler(room, path, now=clock)
    at(second, clock, "2026-12-07T09:01:00")
    assert second.state()["running"] is not None
    at(second, clock, "2026-12-07T09:10:00")
    assert len(room.stops()) == 1
    assert second.state()["history"][0]["status"] == "done"

    second.add({"name": "New room", "start": "2026-12-07T11:00", "duration": 600})
    at(second, clock, "2026-12-07T11:00:00")
    # The application restarts: the control room no longer has this session.
    third = Scheduler(FakeRoom(), path, now=clock)
    at(third, clock, "2026-12-07T11:01:00")
    state = third.state()
    assert state["running"] is None
    assert state["history"][0]["status"] == "interrupted"
    assert state["entries"] == []


# --- thread ----------------------------------------------------------------------------------


def test_thread_runs_the_checks(path, room, clock):
    scheduler = Scheduler(room, path, now=clock, tick=0.01)
    scheduler.add({"start": "2026-12-07T08:00:30", "duration": 600})
    clock.set("2026-12-07T08:00:30")
    scheduler.start()
    scheduler.start()  # a second call does nothing
    try:
        assert room.started.wait(5)
    finally:
        scheduler.close()
    assert len(room.starts()) == 1
    assert scheduler._thread is not None and not scheduler._thread.is_alive()
