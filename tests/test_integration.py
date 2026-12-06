"""End to end: two synthetic stations with two screens each, served over HTTP in this process."""
from __future__ import annotations

import json
import math
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from conftest import (
    FFMPEG,
    KEY,
    LIBX264,
    RunningStation,
    assert_in_sync,
    count_frames,
    video_size,
    wait_for,
    wait_ready,
    wait_session_end,
)
from syncscreen import cli
from syncscreen import ffmpeg as ffmpeg_mod
from syncscreen.capture import FPS
from syncscreen.control import LOCAL, ControlRoom, StationsUnavailable
from syncscreen.network import PeerClient, PeerError

pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]


@pytest.fixture(scope="module")
def live_session(tmp_path_factory):
    """Station A drives a session with station B and changes the recorded
    screens while recording: screens added and removed, B leaves and comes back."""
    if not FFMPEG:
        pytest.skip("ffmpeg not found")
    root = tmp_path_factory.mktemp("two_stations")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ffmpeg_mod, "ENCODERS", [LIBX264])
        a = RunningStation(root, "PC-A", FFMPEG)
        b = RunningStation(root, "PC-B", FFMPEG)
    B = b.address
    seen = {}
    try:
        with pytest.raises(ValueError, match="this station"):
            a.room.add(a.address)
        card = a.room.add(B)
        seen["card"] = dict(card)
        a.room.add(B)  # adding twice keeps one card
        seen["order"] = list(a.room.order)
        wait_ready(a.room, LOCAL)
        wait_ready(a.room, B)
        a.room.set_monitors(LOCAL, [1, 2])
        # Sound: A records what it plays and its microphone, B only its microphone.
        seen["sound_a"] = a.room.set_sound(LOCAL, ["mic", "screen"])
        a.room.set_sound(B, ["mic"])

        state = a.room.start(shown=LOCAL)
        name = state["session"]["name"]
        seen["start"] = state
        seen["a_screens"] = a.station.active_monitors()
        seen["b_screens"] = b.station.active_monitors()
        seen["b_controller"] = b.station.controlled_by
        with pytest.raises(RuntimeError, match="already running"):
            a.room.start()
        with pytest.raises(RuntimeError, match="before recording"):
            a.room.set_quality("1080p")
        with pytest.raises(RuntimeError, match="before recording"):
            a.room.set_sound(LOCAL, [])
        seen["sounds_a"] = [x["source"] for x in a.station.recording_state()["sounds"]]
        seen["sounds_b"] = [x["source"] for x in b.station.recording_state()["sounds"]]
        with pytest.raises(ValueError, match="not being recorded"):
            a.room.switch(f"{B}#2")
        with pytest.raises(ValueError, match="Unknown screen"):
            a.room.switch(f"{LOCAL}#9")
        time.sleep(1.0)
        seen["switch_b"] = a.room.switch(B)["shown"]
        time.sleep(0.8)
        # B adds its second screen while recording, then it goes on air.
        seen["add_b2"] = a.room.set_monitors(B, [1, 2])
        seen["b_screens_after_add"] = b.station.active_monitors()
        seen["switch_b2"] = a.room.switch(f"{B}#2")["shown"]
        time.sleep(0.8)
        # A drops its first screen; the screen on air is not touched.
        seen["remove_a1"] = a.room.set_monitors(LOCAL, [2])
        seen["a_screens_after_remove"] = a.station.active_monitors()
        time.sleep(0.8)
        # B leaves: the video moves to a screen still recording.
        seen["b_leaves"] = a.room.set_monitors(B, [])
        seen["b_recording_after_leave"] = b.station.recording()
        with pytest.raises(ValueError, match="At least one screen"):
            a.room.set_monitors(LOCAL, [])
        with pytest.raises(ValueError, match="not being recorded"):
            a.room.switch(B)
        time.sleep(0.8)
        # B comes back: its earlier files are kept, the new one is a new part.
        seen["b_back"] = a.room.set_monitors(B, [1])
        seen["switch_back"] = a.room.switch(B)["shown"]
        time.sleep(1.0)
        a.room.stop()
        final_state = wait_session_end(a.room)
        yield {
            "a": a, "b": b, "B": B, "name": name, "state": final_state, "room_state": a.room.state(),
            "folder": a.recordings / name, "b_folder": b.recordings / name, "seen": seen,
            "b_controlled_after": b.station.controlled_by,
            "summary": json.loads((a.recordings / name / "session.json").read_text(encoding="utf-8")),
        }
    finally:
        a.shutdown()
        b.shutdown()


def test_station_added(live_session):
    s = live_session
    card = s["seen"]["card"]
    assert card["id"] == s["B"] and card["name"] == "PC-B" and card["status"] == "ready"
    assert abs(card["offset"]) < 0.05
    assert s["seen"]["order"] == [LOCAL, s["B"]]


def test_start_records_the_selected_screens(live_session):
    s, B = live_session, live_session["B"]
    start = s["seen"]["start"]
    assert start["session"]["state"] == "recording" and start["shown"] == f"{LOCAL}#1"
    assert [src["id"] for src in start["sources"]] == [f"{LOCAL}#1", f"{LOCAL}#2", f"{B}#1"]
    assert all(src["recording"] for src in start["sources"])
    assert s["seen"]["a_screens"] == [1, 2] and s["seen"]["b_screens"] == [1]
    assert s["seen"]["b_controller"] == f"127.0.0.1:{s['a'].port}"


def test_live_changes(live_session):
    s, B = live_session, live_session["B"]
    seen = s["seen"]
    assert seen["switch_b"] == f"{B}#1"
    assert seen["b_screens_after_add"] == [1, 2]
    assert [src["id"] for src in seen["add_b2"]["sources"]] == [f"{LOCAL}#1", f"{LOCAL}#2", f"{B}#1", f"{B}#2"]
    assert seen["switch_b2"] == f"{B}#2"
    assert seen["a_screens_after_remove"] == [2]
    assert seen["remove_a1"]["shown"] == f"{B}#2"
    assert seen["b_recording_after_leave"] is False
    assert seen["b_leaves"]["shown"] == f"{LOCAL}#2"
    # Numbers stay fixed during a recording: a screen that left keeps its
    # place, marked as not recorded.
    everything = [f"{LOCAL}#1", f"{LOCAL}#2", f"{B}#1", f"{B}#2"]
    assert [src["id"] for src in seen["b_leaves"]["sources"]] == everything
    assert [src["id"] for src in seen["b_leaves"]["sources"] if src["recording"]] == [f"{LOCAL}#2"]
    assert [src["number"] for src in seen["b_leaves"]["sources"]] == [1, 2, 3, 4]
    assert [src["id"] for src in seen["b_back"]["sources"]] == everything
    assert [src["id"] for src in seen["b_back"]["sources"] if src["recording"]] == [f"{LOCAL}#2", f"{B}#1"]
    assert seen["switch_back"] == f"{B}#1"


def test_session_is_done(live_session):
    s = live_session
    assert s["state"] == "done", s["a"].room.session
    assert s["room_state"]["session"]["message"].startswith("Video ready")
    assert s["room_state"]["session"]["recordings"] == 5
    assert s["b_controlled_after"] is None


def test_session_json(live_session):
    s, B = live_session, live_session["B"]
    summary = s["summary"]
    assert summary["format"] == 2 and summary["status"] == "done" and summary["final"] == "final.mp4"
    assert summary["fps"] == FPS and summary["controller"] == "PC-A" and summary["errors"] == {}
    assert sorted(summary["sources"]) == sorted([
        f"{LOCAL}/PC-A_screen1.mp4", f"{LOCAL}/PC-A_screen2.mp4", f"{B}/PC-B_screen1.mp4",
        f"{B}/PC-B_screen2.mp4", f"{B}/PC-B_screen1_part2.mp4"])
    for rid, source in summary["sources"].items():
        station_id, file = rid.split("/")
        assert source["station_id"] == station_id and source["file"] == file
        assert source["logical"] == f"{station_id}#{source['monitor']}"
        assert source["label"] == f"{source['name']} screen {source['monitor']}"
        assert (s["folder"] / file).is_file()
        assert source["frames"] > 0 and source["t_end"] > source["t0"]
        assert source["error"] is None and source["capture"] == "synthetic" and source["encoder"] == "libx264"
    sources = summary["sources"]
    assert sources[f"{B}/PC-B_screen1.mp4"]["clock_samples"] >= 2
    assert abs(sources[f"{B}/PC-B_screen1.mp4"]["offset_start"]) < 0.05
    # The video runs from the first start to the Stop press (the recordings end just after it).
    assert summary["video_start"] == min(src["t0"] for src in sources.values())
    assert summary["video_end"] == pytest.approx(summary["stopped"])
    assert summary["stopped"] <= max(src["t_end"] for src in sources.values())
    # Removed then rejoined: the two periods of B screen 1 do not overlap.
    assert sources[f"{B}/PC-B_screen1.mp4"]["t_end"] <= sources[f"{B}/PC-B_screen1_part2.mp4"]["t0"]
    assert sources[f"{LOCAL}/PC-A_screen1.mp4"]["t_end"] < sources[f"{LOCAL}/PC-A_screen2.mp4"]["t_end"]
    assert summary["output"] == {"width": 1920, "height": 1080, "encoder": "libx264", "quality": "native",
                                 "chroma": "420"}
    assert not (s["folder"] / "session_journal.json").exists()


def test_switches_and_segments(live_session):
    s, B = live_session, live_session["B"]
    summary = s["summary"]
    order = [f"{LOCAL}#1", f"{B}#1", f"{B}#2", f"{LOCAL}#2", f"{B}#1"]
    assert [sw["source"] for sw in summary["switches"]] == order
    assert [sw["station"] for sw in summary["switches"]] == [LOCAL, B, B, LOCAL, B]
    assert [sw["name"] for sw in summary["switches"]] == [
        "PC-A screen 1", "PC-B screen 1", "PC-B screen 2", "PC-A screen 2", "PC-B screen 1"]
    segments = summary["segments"]
    assert [seg["logical"] for seg in segments] == order
    assert segments[-1]["station"] == f"{B}/PC-B_screen1_part2.mp4"
    assert [seg["name"] for seg in segments] == [sw["name"] for sw in summary["switches"]]
    position = 0
    for seg in segments:
        assert seg["first_frame"] == position and seg["frames"] > 0 and seg["source_frame"] >= 0
        position += seg["frames"]
    assert position == round(summary["video_duration"] * FPS)
    cut_plan = {"fps": summary["fps"], "start": summary["video_start"], "segments": segments}
    assert_in_sync(cut_plan, summary["sources"])


def test_final_video(live_session):
    s = live_session
    final = s["folder"] / "final.mp4"
    assert final.is_file() and final.stat().st_size > 0
    assert count_frames(final) == sum(seg["frames"] for seg in s["summary"]["segments"])
    assert video_size(final) == (1920, 1080)
    assert not (s["folder"] / "_segments").exists()


def test_sound_choice(live_session):
    s = live_session
    cards = {c["id"]: c for c in s["seen"]["sound_a"]["stations"]}
    assert cards[LOCAL]["sound"] == ["screen", "mic"]  # always in the same order
    assert cards[LOCAL]["sound_devices"] == {"screen": "Synthetic screen", "mic": "Synthetic mic"}
    assert s["seen"]["sounds_a"] == ["screen", "mic"] and s["seen"]["sounds_b"] == ["mic"]


def test_sound_files(live_session):
    s, B = live_session, live_session["B"]
    sounds = s["summary"]["sounds"]
    assert sorted(sounds) == sorted([f"{LOCAL}/PC-A_screen_sound.flac", f"{LOCAL}/PC-A_microphone.flac",
                                     f"{B}/PC-B_microphone.flac", f"{B}/PC-B_microphone_part2.flac"])
    for rid, sound in sounds.items():
        assert rid.endswith(sound["file"]) and (s["folder"] / sound["file"]).is_file()
        assert sound["samples"] > 0 and sound["t_end"] > sound["t0"] and sound["error"] is None
        assert sound["device"].startswith("Synthetic") and sound["corrections"] == 0
    # B left then came back: its two periods of sound do not overlap.
    assert sounds[f"{B}/PC-B_microphone.flac"]["t_end"] <= sounds[f"{B}/PC-B_microphone_part2.flac"]["t0"]
    # B keeps its own copy.
    assert (s["b_folder"] / "PC-B_microphone.flac").is_file()


def beep_times(path: Path) -> list[float]:
    """Instants (s) where the synthetic beeps start in the sound of a file.
    A beep already going on at the start of the file is cut: it is left out."""
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-map", "a:0", "-f", "f32le", "-ac", "1",
                          "-ar", "48000", "-"], capture_output=True, check=True).stdout
    loud = np.abs(np.frombuffer(raw, np.float32)) > 0.3
    onsets = np.flatnonzero(loud[1:] & ~loud[:-1]) + 1
    starts = [o for i, o in enumerate(onsets) if i == 0 or o - onsets[i - 1] > 4800]
    if loud[:96].any():
        starts = [o for o in starts if o > 0.06 * 48000]
    return [o / 48000 for o in starts]


def test_final_video_sound_in_sync(live_session):
    """Every synthetic sound beeps at each whole second of its station's
    clock. In the final video each beep lands where the controller places
    that station's clock, to the millisecond. The two stations share one
    clock here: B's place differs from the whole second only by the error of
    its measured offset, the same one its images get."""
    s = live_session
    summary = s["summary"]
    start, duration = summary["video_start"], summary["video_duration"]
    places = []  # where a beep may start in the final video
    whole: set[int] = set()  # seconds with a whole beep well inside the video
    sounds = []
    for x in summary["sounds"].values():
        t0, t_end = x["t0_station"], x["t_end_station"]
        shift_start, shift_end = x["t0"] - t0, x["t_end"] - t_end
        sounds.append((x["file"], round(x["t0"] - start, 4), round(x["t_end"] - start, 4),
                       round(shift_start * 1000, 3), x["corrections"]))
        if t0 % 1.0 < 0.05:  # the file starts inside a beep: that one is cut
            places.append(x["t0"] - start)
        for k in range(math.ceil(t0), math.floor(t_end) + 1):
            at = k - start + shift_start + (shift_end - shift_start) * (k - t0) / (t_end - t0)
            places.append(at)
            if k + 0.05 <= t_end and 0.01 < at < duration - 0.06:
                whole.add(k)
    beeps = beep_times(s["folder"] / "final.mp4")
    detail = {"sounds": sounds, "beeps": beeps, "places": sorted(places)}
    assert len(beeps) >= len(whole) >= 4, detail
    errors_ms = [min(abs(b - e) for e in places) * 1000 for b in beeps]
    assert max(errors_ms) < 1, (errors_ms, detail)


def test_station_b_kept_its_own_recordings(live_session):
    s = live_session
    for file in ("PC-B_screen1.mp4", "PC-B_screen2.mp4", "PC-B_screen1_part2.mp4"):
        own = s["b_folder"] / file
        assert own.is_file(), file
        assert (s["folder"] / file).read_bytes() == own.read_bytes()


def test_recompose_with_screen_names(live_session, capsys, x264_only):
    s = live_session
    code = cli.main(["compose", str(s["folder"]), "--switches", "0:PC-A screen 2, 2:PC-B#2, 3:PC-B",
                     "--output", "rebuilt.mp4"])
    assert code == 0
    rebuilt = s["folder"] / "rebuilt.mp4"
    assert count_frames(rebuilt) == round(s["summary"]["video_duration"] * FPS)
    assert video_size(rebuilt) == (1920, 1080)
    out = capsys.readouterr().out
    assert str(rebuilt) in out and "(1920x1080)" in out


def test_recompose_unknown_screen(live_session):
    with pytest.raises(SystemExit, match="Unknown screen: PC-C"):
        cli.main(["compose", str(live_session["folder"]), "--switches", "0:PC-C"])


@pytest.mark.parametrize("command", ["export", "report"])
def test_export_and_report_commands(live_session, capsys, command):
    assert cli.main([command, str(live_session["folder"])]) == 0
    written = [Path(line) for line in capsys.readouterr().out.split()]
    assert written and all(path.is_file() and path.parent == live_session["folder"] for path in written)


def test_peer_client_against_live_station(live_session):
    b = live_session["b"]
    client = PeerClient(KEY)
    client.verify_peer(b.address)
    offset, trip, _ = client.measure_offset(b.address, samples=3)
    assert abs(offset) < 0.05 and trip >= 0
    assert client.call(b.address, "/api/version")["version"]
    with pytest.raises(PeerError) as missing:
        client.call(b.address, "/api/files/nothing/x.mp4")
    assert missing.value.status == 404
    with pytest.raises(PeerError, match="Unknown station") as refused:
        client.call(b.address, "/api/control/switch", {"source": "nope"})
    assert refused.value.status == 400
    assert refused.value.data == {"error": "Unknown station", "code": None, "params": {}}


# --- a station that went away ------------------------------------------------------------------


@pytest.fixture
def two_stations(tmp_path, x264_only):
    a = RunningStation(tmp_path, "PC-A", FFMPEG)
    b = RunningStation(tmp_path, "PC-B", FFMPEG)
    try:
        yield a, b
    finally:
        a.shutdown()
        b.shutdown()


def test_start_without_unreachable_station(two_stations):
    a, b = two_stations
    a.room.add(b.address)
    wait_ready(a.room)
    b.shutdown()
    with pytest.raises(StationsUnavailable) as excinfo:
        a.room.start()
    assert excinfo.value.ids == [b.address]
    assert a.room.session is None
    assert not a.station.recording()

    state = a.room.start(exclude=[b.address])
    assert state["session"]["state"] == "recording"
    assert a.station.recording()
    time.sleep(1.0)
    a.room.stop()
    assert wait_session_end(a.room) == "done", a.room.session
    summary = json.loads((a.recordings / state["session"]["name"] / "session.json").read_text(encoding="utf-8"))
    assert list(summary["sources"]) == [f"{LOCAL}/PC-A_screen1.mp4"]
    assert [seg["logical"] for seg in summary["segments"]] == [f"{LOCAL}#1"]


def test_unreachable_peer_raises_peer_error(two_stations):
    _, b = two_stations
    address = b.address
    b.shutdown()
    with pytest.raises(PeerError, match="unreachable") as caught:
        PeerClient(KEY).call(address, "/api/info", timeout=2)
    assert caught.value.status is None


def test_peers_are_saved_and_restored(tmp_path, two_stations):
    a, b = two_stations
    peers_file = tmp_path / "peers.json"
    room = ControlRoom(a.station, a.recordings, PeerClient(KEY), FFMPEG, peers_file=peers_file, director=False)
    restored = None
    try:
        wait_ready(room)
        room.add(b.address)
        room.set_monitors(LOCAL, [1, 2])
        room.set_quality("1080p")
        room.set_cursor(False)
        room.set_sound(b.address, ["mic"])
        with pytest.raises(ValueError, match="Unknown sound source"):
            room.set_sound(LOCAL, ["speakers"])
        assert json.loads(peers_file.read_text(encoding="utf-8")) == {
            "stations": [b.address], "selected": {LOCAL: [1, 2], b.address: [1]}, "quality": "1080p",
            "cursor": False, "sound": {b.address: ["mic"]}}
        restored = ControlRoom(a.station, a.recordings, PeerClient(KEY), FFMPEG, peers_file=peers_file,
                               director=False)
        assert restored.quality == "1080p" and restored.cursor is False
        assert wait_for(lambda: b.address in restored.stations, 5)
        assert wait_for(lambda: restored.stations[b.address]["status"] == "ready", 10)
        assert restored.stations[b.address]["selected"] == [1]
        assert restored.stations[b.address]["sound"] == ["mic"] and restored.stations[LOCAL]["sound"] == []
        wait_ready(restored)
        assert restored.stations[LOCAL]["selected"] == [1, 2]
        room.remove(b.address)
        assert json.loads(peers_file.read_text(encoding="utf-8"))["stations"] == []
    finally:
        room.close()
        if restored is not None:
            restored.close()


def test_old_peers_file_is_still_read(tmp_path, two_stations):
    a, b = two_stations
    peers_file = tmp_path / "peers.json"
    peers_file.write_text(json.dumps([b.address]), encoding="utf-8")
    room = ControlRoom(a.station, a.recordings, PeerClient(KEY), FFMPEG, peers_file=peers_file, director=False)
    try:
        assert wait_for(lambda: b.address in room.stations, 5)
        assert wait_for(lambda: room.stations[b.address]["status"] == "ready", 10)
    finally:
        room.close()


def test_station_named_final_keeps_its_recording(tmp_path, ffmpeg_path, x264_only):
    """Regression: a station named "final" used to record into final.mp4,
    which the assembled video then overwrote."""
    station_root = RunningStation(tmp_path, "final", ffmpeg_path)
    try:
        room = station_root.room
        wait_ready(room)
        state = room.start()
        time.sleep(1.0)
        room.stop()
        assert wait_session_end(room) == "done"
        folder = station_root.recordings / state["session"]["name"]
        summary = json.loads((folder / "session.json").read_text(encoding="utf-8"))
        source = summary["sources"][f"{LOCAL}/final_screen1.mp4"]
        assert source["file"] != summary["final"]
        assert count_frames(folder / source["file"]) == source["frames"]
        assert count_frames(folder / "final.mp4") == sum(seg["frames"] for seg in summary["segments"])
    finally:
        station_root.shutdown()


def test_session_json_is_written_before_done(tmp_path, ffmpeg_path, x264_only, monkeypatch):
    from syncscreen import control

    station_root = RunningStation(tmp_path, "PC-A", ffmpeg_path)
    room = station_root.room
    seen = []

    class Recording:
        """json for the control module: notes the session state when session.json is serialized."""

        def __getattr__(self, name):
            return getattr(json, name)

        def dumps(self, obj, *args, **kwargs):
            if isinstance(obj, dict) and "status" in obj and "switches_raw" in obj:
                seen.append(room.session["state"])
            return json.dumps(obj, *args, **kwargs)

    monkeypatch.setattr(control, "json", Recording())
    try:
        wait_ready(room)
        room.start()
        time.sleep(0.5)
        room.stop()
        assert wait_session_end(room) == "done"
        assert seen and "done" not in seen
    finally:
        station_root.shutdown()


def test_station_that_loses_its_recording_joins_again(two_stations):
    """A station restarted during a recording (simulated by stopping its
    recording behind the control room's back): the control room closes its
    recording with what it last saw, shows another screen and makes it join
    again; the video keeps both parts."""
    a, b = two_stations
    a.room.add(b.address)
    wait_ready(a.room)
    wait_ready(a.room, b.address)
    state = a.room.start(shown=f"{b.address}#1")
    name = state["session"]["name"]
    assert state["shown"] == f"{b.address}#1"
    time.sleep(3.0)
    b.station.stop()  # the recording on B ends without the control room
    assert wait_for(lambda: b.station.recording(), 15), "B did not join again"
    state = a.room.state()
    assert state["notice"]["code"] in ("station_restarted", "station_back")
    lost = [r for r in a.room.session["recordings"].values() if r.get("lost")]
    assert len(lost) == 1 and lost[0]["station_id"] == b.address and lost[0]["frames"] > 0
    assert [src["id"] for src in state["sources"]] == [f"{LOCAL}#1", f"{b.address}#1"]
    time.sleep(1.5)
    a.room.stop()
    assert wait_session_end(a.room) == "done", a.room.session
    summary = json.loads((a.recordings / name / "session.json").read_text(encoding="utf-8"))
    assert sorted(summary["sources"]) == sorted([f"{LOCAL}/PC-A_screen1.mp4", f"{b.address}/PC-B_screen1.mp4",
                                                 f"{b.address}/PC-B_screen1_part2.mp4"])
    # Here B kept its first recorder in memory, so its true end replaced the
    # estimate; after a real restart the estimate stays, marked as lost.
    first = summary["sources"][f"{b.address}/PC-B_screen1.mp4"]
    assert first["frames"] > 0 and first["t_end"] <= summary["sources"][f"{b.address}/PC-B_screen1_part2.mp4"]["t0"]
    assert (a.recordings / name / "final.mp4").is_file()


def test_interrupted_session_is_assembled_from_its_journal(two_stations):
    """The control room stops while recording (crash, power cut): after a
    restart, its journal is enough to stop the stations and make the video."""
    a, b = two_stations
    a.room.add(b.address)
    wait_ready(a.room)
    wait_ready(a.room, b.address)
    name = a.room.start()["session"]["name"]
    time.sleep(1.0)
    a.room.switch(f"{b.address}#1")
    time.sleep(1.5)
    with a.room._lock:  # the control room forgets everything, as after a restart
        a.room.session = None
    assert a.room.interrupted() == [name]
    assert b.station.recording() and a.station.recording()
    a.room.recover(name)
    assert wait_session_end(a.room) == "done", a.room.session
    assert not b.station.recording() and not a.station.recording()
    folder = a.recordings / name
    summary = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    assert sorted(summary["sources"]) == sorted([f"{LOCAL}/PC-A_screen1.mp4", f"{b.address}/PC-B_screen1.mp4"])
    assert [sw["source"] for sw in summary["switches"]] == [f"{LOCAL}#1", f"{b.address}#1"]
    assert (folder / "final.mp4").is_file() and not (folder / "session_journal.json").exists()
    assert a.room.interrupted() == []
    assert a.room.state()["notice"]["code"] == "session_recovered"
