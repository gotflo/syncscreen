"""The shared tool registry, on a fake control room and a fake scheduler."""
from __future__ import annotations

import base64
import json
from datetime import datetime

import pytest

from ai_fakes import JPEG, FakeRoom, FakeScheduler
from syncscreen.ai.evaluate import DemoRoom, lab_layout
from syncscreen.ai.tools import (
    TOOL_NAMES,
    TOOLS,
    Toolbox,
    ToolError,
    check_args,
    describe_state,
    now_text,
    resolve_source,
    resolve_station,
    screen_index,
    screen_list,
    tool_specs,
)


@pytest.fixture
def room():
    return FakeRoom()


@pytest.fixture
def box(room):
    return Toolbox(room, FakeScheduler())


def test_registry_is_consistent():
    assert len(TOOL_NAMES) == len(set(TOOL_NAMES))
    for tool in TOOLS:
        assert tool.schema["type"] == "object"
        assert set(tool.schema.get("required", [])) <= set(tool.schema["properties"])
        assert tool.description
    assert {"get_state", "start_recording", "stop_recording", "show_source", "set_screens", "add_marker",
            "add_station", "look_at_screen", "schedule_recording", "list_schedules",
            "cancel_schedule"} <= set(TOOL_NAMES)
    assert "schedule_recording" not in [t["name"] for t in tool_specs(with_schedule=False)]


def test_schedule_tools_need_a_scheduler(room):
    box = Toolbox(room)
    assert "list_schedules" not in [t["name"] for t in box.specs()]
    with pytest.raises(ValueError, match="Unknown tool"):
        box.run("list_schedules", {})


def test_resolve_station(room):
    state = room.state()
    assert resolve_station(state, "this PC") == "local"
    assert resolve_station(state, "ce pc") == "local"
    assert resolve_station(state, "2") == "10.0.0.2:5000"
    assert resolve_station(state, "PC 2") == "10.0.0.2:5000"
    assert resolve_station(state, "pc-sim") == "10.0.0.2:5000"
    assert resolve_station(state, "sim") == "10.0.0.2:5000"
    assert resolve_station(state, "10.0.0.2:5000") == "10.0.0.2:5000"
    with pytest.raises(ValueError, match="PC-SIM"):
        resolve_station(state, "nowhere")
    with pytest.raises(ValueError):
        resolve_station(state, "")


def test_resolve_station_by_words():
    state = DemoRoom(lab_layout()).state()
    assert resolve_station(state, "le PC du simulateur") == "10.0.0.2:5000"
    assert resolve_station(state, "the simulator computer") == "10.0.0.2:5000"
    assert resolve_station(state, "PC deux") == "10.0.0.2:5000"
    assert resolve_station(state, "le troisième poste") == "10.0.0.3:5000"
    assert resolve_station(state, "l'ordinateur EEG") == "10.0.0.3:5000"
    assert resolve_station(state, "cet ordinateur") == "local"
    with pytest.raises(ValueError, match="Use the number or the exact name"):
        resolve_station(state, "PC")  # every station is a PC
    with pytest.raises(ValueError):
        resolve_station(state, "PC 4")


def test_screen_words():
    state = DemoRoom(lab_layout()).state()
    assert screen_index(state, "local", "écran principal") == 1
    assert screen_index(state, "local", "second screen") == 2
    assert screen_index(state, "local", "le dernier") == 2
    assert screen_index(state, "local", "écran 2") == 2
    assert screen_list(state, "10.0.0.2:5000", "les deux") == [1, 2]
    assert screen_list(state, "10.0.0.2:5000", "1 et 2") == [1, 2]
    with pytest.raises(ValueError, match=r"Screens of PC-EEG: \[1\]"):
        screen_index(state, "10.0.0.3:5000", 2)


def test_arguments_get_helpful_errors(box):
    with pytest.raises(ValueError, match="Unknown argument.*monitor.*Allowed: source, screen"):
        check_args(box.tool("show_source"), {"source": "2", "monitor": 2})
    with pytest.raises(ValueError, match="'mode' must be one of set, add, remove"):
        box.run("set_screens", {"station": "2", "screens": [1], "mode": "replace"})


def test_start_with_screens():
    room = DemoRoom(lab_layout())
    result = Toolbox(room).run("start_recording", {"screens": {"PC 2": "les deux", "ce PC": [2]}})
    assert room.calls[:2] == [("set_monitors", "10.0.0.2:5000", [1, 2]), ("set_monitors", "local", [2])]
    assert room.calls[2][0] == "start" and "PC-SIM: screens 1, 2" in result.text


def test_add_and_remove_screens_during_a_recording():
    room = DemoRoom(lab_layout())
    box = Toolbox(room)
    room.start()
    box.run("set_screens", {"station": "simulateur", "screens": [2], "mode": "add"})
    assert room.stations[1]["active"] == [1, 2]
    box.run("set_screens", {"station": "simulateur", "screens": [1], "mode": "remove"})
    assert room.stations[1]["active"] == [2]
    with pytest.raises(ValueError, match=r"not selected. Selected now: \[2\]"):
        box.run("set_screens", {"station": "simulateur", "screens": [1], "mode": "remove"})


def test_resolve_source(room):
    room.stations[0]["selected"] = [1, 2]
    state = room.state()
    assert resolve_source(state, "PC-SIM") == "10.0.0.2:5000#1"  # its source label
    assert resolve_source(state, "2") == "10.0.0.2:5000"
    assert resolve_source(state, "STUDIO screen 2") == "local#2"
    assert resolve_source(state, "local#2") == "local#2"
    assert resolve_source(state, "1", screen=2) == "local#2"
    assert resolve_source(state, "1#1") == "local#1"
    with pytest.raises(ValueError, match="Unknown screen 5"):
        resolve_source(state, "this pc", screen=5)


def test_describe_state(room):
    room.start()
    data = describe_state(room.state())
    assert [s["number"] for s in data["stations"]] == [1, 2]
    assert data["stations"][0]["this_pc"] is True
    assert data["stations"][0]["screens"][0] == {"index": 1, "size": "1920x1080", "primary": True,
                                                 "selected": True, "recording": True}
    assert data["session"]["state"] == "recording" and data["session"]["markers"] == 0
    assert data["sources"][0]["shown"] is True


def test_get_state_is_json(box):
    result = box.run("get_state", {})
    assert json.loads(result.text)["stations"][1]["name"] == "PC-SIM"


def test_start_with_shown_source_and_exclusion(box, room):
    result = box.run("start_recording", {"show": "2", "exclude": ["this pc"]})
    assert room.calls[-1] == ("start", "10.0.0.2:5000", ["local"])
    assert "PC-SIM" in result.text and result.summary == "started the recording"


def test_start_reports_unavailable_stations(box, room):
    room.unavailable = ["10.0.0.2:5000"]
    with pytest.raises(ToolError, match="PC-SIM.*exclude"):
        box.run("start_recording", {})


def test_show_stop_marker_station_tools(box, room):
    room.stations[0]["selected"] = [1, 2]
    room.start()
    assert box.run("show_source", {"source": "PC-SIM"}).summary == "showed PC-SIM"
    assert room.calls[-1] == ("switch", "10.0.0.2:5000#1")
    assert box.run("show_source", {"source": "this pc", "screen": 2}).summary == "showed STUDIO screen 2"
    box.run("add_marker", {"label": "  alarm   on  "})
    assert room.calls[-1] == ("mark", "alarm on", "assistant")
    assert box.run("add_station", {"address": "10.0.0.9"}).summary == "added NEW-PC"
    box.run("remove_station", {"station": "2"})
    assert room.calls[-1] == ("remove", "10.0.0.2:5000")
    box.run("run_sync_test", {"count": 99})
    assert room.calls[-1] == ("validate", 20, 1.5)
    box.run("stop_recording", {})
    assert room.calls[-1] == ("stop",)


def test_set_screens(box, room):
    result = box.run("set_screens", {"station": "this PC", "screens": [1, "2"]})
    assert room.calls[-1] == ("set_monitors", "local", [1, 2])
    assert "1, 2" in result.text
    result = box.run("set_screens", {"station": "2", "screens": []})
    assert room.calls[-1] == ("set_monitors", "10.0.0.2:5000", [])
    assert "leaves the recording" in result.text
    with pytest.raises(ValueError, match="Unknown screen 3"):
        box.run("set_screens", {"station": "2", "screens": [3]})


def test_look_at_screen_with_and_without_vision(box, room):
    result = box.run("look_at_screen", {"station": "1", "screen": 2})
    assert result.image == JPEG
    assert room.calls[-1] == ("preview", "local", 1024, 2)
    payload = result.to_json()
    assert base64.b64decode(payload["image"]) == JPEG and payload["media_type"] == "image/jpeg"
    count = len(room.calls)
    blind = box.run("look_at_screen", {"station": "1"}, vision=False)
    assert blind.image is None and "cannot see" in blind.text
    assert len(room.calls) == count  # no screen capture for a model that cannot see


def test_arguments_are_checked(box):
    with pytest.raises(ValueError, match="Missing"):
        box.run("add_marker", {})
    with pytest.raises(ValueError, match="Unknown argument"):
        box.run("add_marker", {"label": "x", "colour": "red"})
    with pytest.raises(ValueError, match="object"):
        box.run("add_marker", ["x"])


def test_call_json_never_raises(box):
    answer = box.call_json("add_marker", {"label": "x"})  # no recording in progress
    assert answer["ok"] is False and answer["text"].startswith("Error: Markers need")
    assert box.call_json("nope")["ok"] is False
    assert box.call_json("get_state")["ok"] is True


def test_schedule_weekly_recording(box):
    result = box.run("schedule_recording", {
        "name": "Pilot study", "start": "2026-12-07T09:00:00", "duration_minutes": 45, "repeat": "weekly",
        "days": ["lundi", 2], "screens": {"PC-SIM": [1], "this pc": [1, 2]}, "show": "2"})
    entry = box.scheduler.added[-1]
    assert entry == {"name": "Pilot study", "start": "2026-12-07T09:00", "duration": 2700,
                     "repeat": {"every": "week", "days": [0, 2]},
                     "screens": {"10.0.0.2:5000": [1], "local": [1, 2]}, "shown": "10.0.0.2:5000"}
    assert "id s1" in result.text


def test_schedule_once_with_end_and_daily_default_name(box):
    box.run("schedule_recording", {"start": "2026-12-07T09:00", "end": "2026-12-07T10:30"})
    assert box.scheduler.added[-1] == {"name": "Recording 2026-12-07 09:00", "start": "2026-12-07T09:00",
                                       "end": "2026-12-07T10:30"}
    box.run("schedule_recording", {"start": "2026-12-09T14:00", "duration_minutes": 10, "repeat": "weekly"})
    assert box.scheduler.added[-1]["repeat"] == {"every": "week", "days": [2]}  # the start day: Wednesday
    box.run("schedule_recording", {"start": "2026-12-09T14:00", "duration_minutes": 10, "repeat": "daily"})
    assert box.scheduler.added[-1]["repeat"] == {"every": "day"}


@pytest.mark.parametrize("args, message", [
    ({"start": "2026-12-07T09:00"}, "end time or the duration"),
    ({"start": "2026-12-07T09:00", "end": "2026-12-07T08:00"}, "after the start"),
    ({"start": "tomorrow", "duration_minutes": 5}, "ISO"),
    ({"start": "2026-12-07T09:00", "duration_minutes": 5, "repeat": "weekly", "days": [9]}, "Monday"),
    ({"start": "2026-12-07T09:00", "duration_minutes": 0}, "positive"),
])
def test_schedule_errors(box, args, message):
    with pytest.raises(ValueError, match=message):
        box.run("schedule_recording", args)


def test_list_and_cancel_schedules(box):
    box.run("schedule_recording", {"name": "Morning", "start": "2026-12-07T09:00", "duration_minutes": 5})
    box.run("schedule_recording", {"name": "Evening", "start": "2026-12-07T18:00", "duration_minutes": 5})
    listed = json.loads(box.run("list_schedules", {}).text)
    assert [e["name"] for e in listed["schedules"]] == ["Morning", "Evening"]
    assert listed["next_runs"][0]["id"] == "s1"
    assert box.run("cancel_schedule", {"id": "s2"}).summary == "cancelled Evening"
    assert box.run("cancel_schedule", {"id": "morning"}).summary == "cancelled Morning"
    with pytest.raises(ValueError, match="No single"):
        box.run("cancel_schedule", {"id": "s9"})


def test_now_text():
    text = now_text(datetime(2026, 12, 6, 9, 5))
    assert text.startswith("2026-12-06 09:05 (Sunday") and "2026-12-07" in text
