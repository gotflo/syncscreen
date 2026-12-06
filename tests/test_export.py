"""Export of a session to editing timelines (export.py): EDL, OpenTimelineIO, FCPXML."""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET  # noqa: S405 - parses files written by the test itself
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from syncscreen import compose, control, export

FPS = 30
T0 = 1_800_000_000.0
DRIFT = 30e-6
REMOTE = "192.168.1.20:5000"


def make_summary() -> dict:
    """A session.json as control._finalize writes it: the controller's own station and one
    remote station whose clock runs 30 ppm fast, measured every 15 s with jitter and one outlier."""
    rng = np.random.default_rng(7)

    def true_offset(t: float) -> float:
        return 2.345 + DRIFT * (t - T0)

    samples = [[true_offset(T0 - 1 + 15 * i) + float(rng.normal(0, 0.0005)), float(rng.uniform(0.002, 0.004)),
                T0 - 1 + 15 * i] for i in range(42)]
    samples.insert(10, [true_offset(T0 + 150) + 0.120, 0.250, T0 + 150])
    offset, drift = control.fit_clock_offset(samples)
    t0_station = T0 + 0.35 + true_offset(T0 + 0.35)
    t_end_station = t0_station + 600
    common = {"capture": "dxcam", "encoder": "libx264", "monitor": 0, "error": None, "frames": 18000}
    local = dict(common, name="PC-CTRL", address=None, file="PC-CTRL.mp4", t0=T0 + 0.2, t_end=T0 + 600.2,
                 t0_station=T0 + 0.2, t_end_station=T0 + 600.2, offset_start=0.0, offset_end=0.0, drift_ppm=0.0,
                 clock_samples=0, best_round_trip_ms=0.0, repeated=12, width=1920, height=1080)
    remote = dict(common, name="PC-SIM", address=REMOTE, file="PC-SIM.mp4",
                  t0=control.to_controller_time(t0_station, offset),
                  t_end=control.to_controller_time(t_end_station, offset),
                  t0_station=t0_station, t_end_station=t_end_station,
                  offset_start=offset(t0_station), offset_end=offset(t_end_station),
                  drift_ppm=round(drift * 1e6, 2), clock_samples=len(samples),
                  best_round_trip_ms=round(min(s[1] for s in samples) * 1000, 2),
                  repeated=40, width=2560, height=1440)
    sources = {"local": local, REMOTE: remote}
    switches = [[T0 + 0.35, "local"], [T0 + 60, REMOTE], [T0 + 200.5, "local"], [T0 + 400, REMOTE]]
    cut = compose.plan(sources, switches, FPS)
    names = {i: s["name"] for i, s in sources.items()}
    start = cut["start"]
    markers = [{"t": T0 + 100, "seconds": round(T0 + 100 - start, 3), "label": "Engine failure", "source": "operator"},
               {"t": T0 + 450.25, "seconds": round(T0 + 450.25 - start, 3), "label": "Alarm\nacknowledged",
                "source": "simulator"},
               {"t": T0 + 900, "seconds": round(T0 + 900 - start, 3), "label": "After the end", "source": "test"}]
    return {
        "name": "session_20261206_101500", "fps": FPS, "controller": "PC-CTRL",
        "video_start": start, "video_end": cut["end"], "video_duration": cut["frames"] / FPS,
        "status": "done", "final": "final.mp4", "sources": sources,
        "switches": [{"t": t, "seconds": round(max(0.0, t - start), 3), "station": i, "name": names[i]}
                     for t, i in switches],
        "switches_raw": switches,
        "segments": [dict(seg, name=names[seg["station"]]) for seg in cut["segments"]],
        "clock_samples": {REMOTE: samples}, "errors": {}, "markers": markers,
    }


@pytest.fixture
def summary() -> dict:
    return make_summary()


def tc_frames(text: str, fps: int = FPS) -> int:
    hours, minutes, seconds, frames = (int(x) for x in text.split(":"))
    return ((hours * 60 + minutes) * 60 + seconds) * fps + frames


def timeline_origin(summary: dict) -> float:
    return min(min(s["t0"] for s in summary["sources"].values()), summary["video_start"])


def program_offset(summary: dict) -> int:
    return round((summary["video_start"] - timeline_origin(summary)) * FPS)


def test_synthetic_session_is_realistic(summary):
    assert len(summary["segments"]) == 4
    assert summary["sources"][REMOTE]["drift_ppm"] == pytest.approx(30, abs=5)
    # The remote station starts a few frames after the controller.
    assert 3 <= (summary["sources"][REMOTE]["t0"] - summary["sources"]["local"]["t0"]) * FPS <= 6


# --- EDL -----------------------------------------------------------------------------------


def test_timecode_non_drop_frame():
    assert export.timecode(0, 30) == "00:00:00:00"
    assert export.timecode(29, 30) == "00:00:00:29"
    assert export.timecode(30 * 3661 + 5, 30) == "01:01:01:05"
    assert export.timecode(25 * 60, 25) == "00:01:00:00"
    # 29.97 fps counts at the nominal 30 frames per second, without dropping numbers.
    assert export.timecode(30 * 60, 30000 / 1001) == "00:01:00:00"


def read_edl(path: Path) -> tuple[list[list[str]], list[str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    events = [line.split() for line in lines if re.match(r"^\d{3,}\s", line)]
    return events, lines


def test_edl_events_match_segments(tmp_path, summary):
    path = export.export_edl(summary, tmp_path / "cut.edl")
    events, lines = read_edl(path)
    assert lines[0] == "TITLE: session_20261206_101500"
    assert lines[1] == "FCM: NON-DROP FRAME"
    assert b"\r\n" in path.read_bytes()
    segments = summary["segments"]
    assert len(events) == len(segments)
    position = 0
    for number, (event, seg) in enumerate(zip(events, segments, strict=True), 1):
        assert event[0] == f"{number:03d}"
        assert event[1] == summary["sources"][seg["station"]]["file"]
        assert event[2:4] == ["V", "C"]
        src_in, src_out, rec_in, rec_out = (tc_frames(x) for x in event[4:8])
        assert src_in == seg["source_frame"]
        assert src_out - src_in == seg["frames"]
        assert rec_in == seg["first_frame"] == position
        assert rec_out - rec_in == seg["frames"]
        position = rec_out
    assert position == round(summary["video_duration"] * FPS)
    clip_names = [line for line in lines if line.startswith("* FROM CLIP NAME: ")]
    assert clip_names == [f"* FROM CLIP NAME: {summary['sources'][s['station']]['file']}" for s in segments]


def test_edl_markers_are_locators_under_their_event(tmp_path, summary):
    _, lines = read_edl(export.export_edl(summary, tmp_path / "cut.edl"))
    locators = [(i, line) for i, line in enumerate(lines) if line.startswith("* LOC: ")]
    # The third marker lies after the end of the video.
    assert len(locators) == 2
    assert locators[0][1].endswith("Engine failure (operator)")
    assert locators[1][1].endswith("Alarm acknowledged (simulator)")
    for (index, line), marker in zip(locators, summary["markers"], strict=False):
        frame = tc_frames(line.split()[2])
        assert frame == round((marker["t"] - summary["video_start"]) * FPS)
        event = next(lines[j] for j in range(index, -1, -1) if re.match(r"^\d{3}\s", lines[j]))
        rec_in, rec_out = (tc_frames(x) for x in event.split()[6:8])
        assert rec_in <= frame < rec_out


def test_edl_without_markers(tmp_path, summary):
    del summary["markers"]
    _, lines = read_edl(export.export_edl(summary, tmp_path / "cut.edl"))
    assert not [line for line in lines if line.startswith("* LOC:")]


def test_edl_reel_names_are_plain_ascii(tmp_path, summary):
    summary["sources"][REMOTE]["file"] = "Poste de pilotage é.mp4"
    events, lines = read_edl(export.export_edl(summary, tmp_path / "cut.edl"))
    assert {e[1] for e in events} == {"PC-CTRL.mp4", "Poste_de_pilotage__.mp4"}
    assert "* FROM CLIP NAME: Poste de pilotage é.mp4" in lines


def test_segments_rebuilt_when_the_session_was_not_assembled(tmp_path, summary):
    expected = [(s["station"], s["first_frame"], s["frames"], s["source_frame"]) for s in summary["segments"]]
    for key in ("segments", "video_start", "video_end", "video_duration", "final"):
        summary.pop(key)
    summary["status"] = "incomplete"
    events, _ = read_edl(export.export_edl(summary, tmp_path / "cut.edl"))
    assert [(tc_frames(e[6]), tc_frames(e[7]) - tc_frames(e[6]), tc_frames(e[4])) for e in events] == \
           [(first, frames, source) for _, first, frames, source in expected]


def test_session_without_source_is_refused(tmp_path, summary):
    summary["sources"] = {}
    with pytest.raises(ValueError, match="no source"):
        export.export_edl(summary, tmp_path / "cut.edl")


# --- OpenTimelineIO ---------------------------------------------------------------------------

OTIO_FIELDS = {
    "Timeline.1": {"global_start_time", "metadata", "name", "tracks"},
    "Stack.1": {"effects", "enabled", "markers", "metadata", "name", "source_range", "children"},
    "Track.1": {"effects", "enabled", "kind", "markers", "metadata", "name", "source_range", "children"},
    "Clip.2": {"active_media_reference_key", "effects", "enabled", "markers", "media_references", "metadata", "name",
               "source_range"},
    "Gap.1": {"effects", "enabled", "markers", "metadata", "name", "source_range"},
    "ExternalReference.1": {"available_image_bounds", "available_range", "metadata", "name", "target_url"},
    "Marker.2": {"color", "comment", "marked_range", "metadata", "name"},
    "RationalTime.1": {"rate", "value"},
    "TimeRange.1": {"duration", "start_time"},
}


def schema_objects(node, found=None) -> list[dict]:
    """Every OTIO object of a document, metadata excluded."""
    found = [] if found is None else found
    if isinstance(node, dict):
        if "OTIO_SCHEMA" in node:
            found.append(node)
        for key, value in node.items():
            if key != "metadata":
                schema_objects(value, found)
    elif isinstance(node, list):
        for value in node:
            schema_objects(value, found)
    return found


def frames(time_range: dict) -> tuple[int, int]:
    start, duration = time_range["start_time"], time_range["duration"]
    assert start["rate"] == duration["rate"] == FPS
    assert float(start["value"]).is_integer() and float(duration["value"]).is_integer()
    return int(start["value"]), int(duration["value"])


def track_layout(track: dict) -> list[tuple[str, int, int, int, dict]]:
    """(schema, position, source start, duration, item) of every item of a track."""
    position, result = 0, []
    for item in track["children"]:
        start, duration = frames(item["source_range"])
        result.append((item["OTIO_SCHEMA"], position, start, duration, item))
        position += duration
    return result


def test_otio_follows_the_serialized_schema(tmp_path, summary):
    path = export.export_otio(summary, tmp_path / "session.otio")
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["OTIO_SCHEMA"] == "Timeline.1"
    objects = schema_objects(document)
    assert {o["OTIO_SCHEMA"] for o in objects} <= set(OTIO_FIELDS)
    for obj in objects:
        assert set(obj) - {"OTIO_SCHEMA"} == OTIO_FIELDS[obj["OTIO_SCHEMA"]], obj["OTIO_SCHEMA"]
    assert document["tracks"]["OTIO_SCHEMA"] == "Stack.1"


def test_otio_tracks_hold_full_recordings_and_the_cut(tmp_path, summary):
    document = json.loads(export.export_otio(summary, tmp_path / "session.otio").read_text(encoding="utf-8"))
    tracks = document["tracks"]["children"]
    assert [t["name"] for t in tracks] == ["PC-CTRL", "PC-SIM", "Program"]
    assert {t["kind"] for t in tracks} == {"Video"}
    origin = timeline_origin(summary)
    positions = {}
    for track, (station_id, src) in zip(tracks[:2], summary["sources"].items(), strict=True):
        items = track_layout(track)
        clips = [i for i in items if i[0] == "Clip.2"]
        assert len(clips) == 1
        _, position, start, duration, clip = clips[0]
        assert position == round((src["t0"] - origin) * FPS)
        assert (start, duration) == (0, src["frames"])
        reference = clip["media_references"][clip["active_media_reference_key"]]
        assert reference["OTIO_SCHEMA"] == "ExternalReference.1"
        assert reference["target_url"] == (tmp_path / src["file"]).resolve().as_uri()
        assert frames(reference["available_range"]) == (0, src["frames"])
        positions[station_id] = position
    assert positions["local"] == 0 and 3 <= positions[REMOTE] <= 6

    program = track_layout(tracks[2])
    gaps = [i for i in program if i[0] == "Gap.1"]
    assert sum(i[3] for i in gaps) == program_offset(summary)
    clips = [i for i in program if i[0] == "Clip.2"]
    assert len(clips) == len(summary["segments"])
    for (_, position, start, duration, clip), seg in zip(clips, summary["segments"], strict=True):
        assert position == program_offset(summary) + seg["first_frame"]
        assert (start, duration) == (seg["source_frame"], seg["frames"])
        assert clip["name"] == seg["name"]
        url = clip["media_references"]["DEFAULT_MEDIA"]["target_url"]
        assert url.endswith(summary["sources"][seg["station"]]["file"])
        # The cut shows the same frame as the full recording of its station at that place
        # (within a frame: the cut also corrects the 30 ppm drift).
        assert abs(position - positions[seg["station"]] - start) <= 1
    total = sum(i[3] for i in program)
    assert total == program_offset(summary) + round(summary["video_duration"] * FPS)


def test_otio_markers(tmp_path, summary):
    document = json.loads(export.export_otio(summary, tmp_path / "session.otio").read_text(encoding="utf-8"))
    markers = document["tracks"]["markers"]
    assert [m["name"] for m in markers] == ["Engine failure", "Alarm acknowledged"]
    assert [m["comment"] for m in markers] == ["operator", "simulator"]
    for marker, source in zip(markers, summary["markers"], strict=False):
        start, duration = frames(marker["marked_range"])
        assert start == program_offset(summary) + round((source["t"] - summary["video_start"]) * FPS)
        assert duration == 1


def test_otio_without_markers(tmp_path, summary):
    del summary["markers"]
    document = json.loads(export.export_otio(summary, tmp_path / "session.otio").read_text(encoding="utf-8"))
    assert document["tracks"]["markers"] == []


def test_otio_reads_with_the_reference_library(tmp_path, summary):
    otio = pytest.importorskip("opentimelineio")
    timeline = otio.adapters.read_from_file(str(export.export_otio(summary, tmp_path / "session.otio")))
    assert len(timeline.tracks) == 3
    assert len(list(timeline.find_clips())) == 2 + len(summary["segments"])


# --- FCPXML -----------------------------------------------------------------------------------


def fcp_frames(value: str) -> int:
    assert value.endswith("s")
    count = Fraction(value[:-1]) * FPS
    assert count.denominator == 1, value
    return int(count)


def test_fcpxml_is_well_formed(tmp_path, summary):
    path = export.export_fcpxml(summary, tmp_path / "session.fcpxml")
    text = path.read_text(encoding="utf-8")
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>')
    root = ET.fromstring(text.encode("utf-8"))  # noqa: S314 - file written by this test
    assert root.tag == "fcpxml" and root.get("version") == "1.9"
    assert [child.tag for child in root] == ["resources", "library"]
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    assert len(ids) == len(set(ids))
    for element in root.iter():
        for attr in ("ref", "format"):
            if element.get(attr):
                assert element.get(attr) in ids
        # Every time is a whole number of frames.
        for attr in ("offset", "start", "duration"):
            if element.get(attr):
                fcp_frames(element.get(attr))


def test_fcpxml_assets_and_sequence(tmp_path, summary):
    root = ET.parse(export.export_fcpxml(summary, tmp_path / "session.fcpxml")).getroot()  # noqa: S314
    formats = {f.get("id"): f for f in root.iter("format")}
    assert {(f.get("width"), f.get("height")) for f in formats.values()} == {("1920", "1080"), ("2560", "1440")}
    assert {f.get("frameDuration") for f in formats.values()} == {"1/30s"}
    assets = {a.get("id"): a for a in root.iter("asset")}
    assert [a.get("name") for a in assets.values()] == ["PC-CTRL", "PC-SIM"]
    for asset, src in zip(assets.values(), summary["sources"].values(), strict=True):
        assert fcp_frames(asset.get("duration")) == src["frames"]
        assert formats[asset.get("format")].get("width") == str(src["width"])
        reps = asset.findall("media-rep")
        assert len(reps) == 1 and reps[0].get("kind") == "original-media"
        assert reps[0].get("src") == (tmp_path / src["file"]).resolve().as_uri()

    sequence = root.find("library/event/project/sequence")
    assert sequence is not None and sequence.get("tcFormat") == "NDF"
    assert formats[sequence.get("format")].get("width") == "1920"
    gaps = sequence.findall("spine/gap")
    assert len(gaps) == 1
    gap = gaps[0]
    assert fcp_frames(gap.get("duration")) == fcp_frames(sequence.get("duration"))
    clips = gap.findall("asset-clip")
    by_lane: dict[str, list] = {}
    for clip in clips:
        by_lane.setdefault(clip.get("lane"), []).append(clip)
    assert sorted(by_lane) == ["1", "2", "3"]
    origin = timeline_origin(summary)
    for lane, src in zip(("1", "2"), summary["sources"].values(), strict=True):
        (full,) = by_lane[lane]
        assert assets[full.get("ref")].get("name") == src["name"]
        assert fcp_frames(full.get("offset")) == round((src["t0"] - origin) * FPS)
        assert fcp_frames(full.get("duration")) == src["frames"]
    program = by_lane["3"]
    assert len(program) == len(summary["segments"])
    for clip, seg in zip(program, summary["segments"], strict=True):
        assert assets[clip.get("ref")].get("name") == seg["name"]
        assert fcp_frames(clip.get("offset")) == program_offset(summary) + seg["first_frame"]
        assert fcp_frames(clip.get("start")) == seg["source_frame"]
        assert fcp_frames(clip.get("duration")) == seg["frames"]
    markers = gap.findall("marker")
    assert [m.get("value") for m in markers] == ["Engine failure", "Alarm acknowledged"]
    assert [m.get("note") for m in markers] == ["operator", "simulator"]
    # Markers come after the clips, as the DTD requires.
    children = [child.tag for child in gap]
    assert children.index("marker") > max(i for i, tag in enumerate(children) if tag == "asset-clip")


def test_fcpxml_ntsc_rate():
    assert export._Clock(30000 / 1001)(1) == "1001/30000s"
    assert export._Clock(30000 / 1001)(30000) == "1001s"
    assert export._Clock(25)(50) == "2s"
    assert export._Clock(30)(45) == "45/30s"


def multi_screen_summary() -> dict:
    """The controller records two screens; the remote screen is removed, then added back."""
    def rec(name, logical, monitor, file, t0, t_end, width=1920, height=1080):
        return {"name": name, "logical": logical, "station": logical.split("#")[0], "monitor": monitor,
                "file": file, "t0": T0 + t0, "t_end": T0 + t_end, "frames": round((t_end - t0) * FPS),
                "repeated": 0, "width": width, "height": height}

    sources = {
        "local#0": rec("PC-CTRL", "local#0", 0, "PC-CTRL.mp4", 0, 300),
        "local#1": rec("PC-CTRL", "local#1", 1, "PC-CTRL_2.mp4", 0, 300),
        "sim#0/1": rec("PC-SIM", "sim#0", 0, "PC-SIM.mp4", 0.1, 100),
        "sim#0/2": rec("PC-SIM", "sim#0", 0, "PC-SIM_2.mp4", 150, 300, 2560, 1440),
    }
    switches = [[T0, "local#0"], [T0 + 50, "sim#0"], [T0 + 120, "local#1"], [T0 + 200, "sim#0"]]
    cut = compose.plan(sources, switches, FPS)
    return {"name": "session_multi", "fps": FPS, "controller": "PC-CTRL", "video_start": cut["start"],
            "video_end": cut["end"], "video_duration": cut["frames"] / FPS, "status": "done",
            "final": "final.mp4", "sources": sources, "switches_raw": switches,
            "segments": [dict(seg, name=sources[seg["station"]]["name"]) for seg in cut["segments"]],
            "clock_samples": {}, "errors": {}}


def test_one_track_per_screen_with_every_recording(tmp_path):
    summary = multi_screen_summary()
    document = json.loads(export.export_otio(summary, tmp_path / "s.otio").read_text(encoding="utf-8"))
    tracks = document["tracks"]["children"]
    assert [t["name"] for t in tracks] == ["PC-CTRL #0", "PC-CTRL #1", "PC-SIM", "Program"]
    origin = timeline_origin(summary)
    sim = [i for i in track_layout(tracks[2]) if i[0] == "Clip.2"]
    assert len(sim) == 2
    for (_, position, start, duration, clip), rid in zip(sim, ("sim#0/1", "sim#0/2"), strict=True):
        src = summary["sources"][rid]
        assert position == round((src["t0"] - origin) * FPS)
        assert (start, duration) == (0, src["frames"])
        assert clip["media_references"]["DEFAULT_MEDIA"]["target_url"].endswith(src["file"])
    program = [i for i in track_layout(tracks[3]) if i[0] == "Clip.2"]
    recordings = [p[4]["metadata"]["syncscreen"]["recording"] for p in program]
    assert recordings == [s["station"] for s in summary["segments"]]
    for (_, position, start, _, _), seg in zip(program, summary["segments"], strict=True):
        full = next(i for t in tracks[:3] for i in track_layout(t) if i[0] == "Clip.2"
                    and i[4]["metadata"]["syncscreen"]["recording"] == seg["station"])
        assert abs(position - full[1] - start) <= 1

    events, _ = read_edl(export.export_edl(summary, tmp_path / "s.edl"))
    assert [e[1] for e in events] == [summary["sources"][s["station"]]["file"] for s in summary["segments"]]

    root = ET.parse(export.export_fcpxml(summary, tmp_path / "s.fcpxml")).getroot()  # noqa: S314
    assert len(root.findall("resources/asset")) == 4
    lanes: dict[str, int] = {}
    for clip in root.iter("asset-clip"):
        lanes[clip.get("lane")] = lanes.get(clip.get("lane"), 0) + 1
    assert lanes == {"1": 1, "2": 1, "3": 2, "4": len(summary["segments"])}


def test_overlapping_recordings_of_one_screen_do_not_overlap_on_the_track():
    summary = multi_screen_summary()
    summary["sources"]["sim#0/2"]["t0"] = T0 + 90  # starts 10 s before the first one ends
    summary["sources"]["sim#0/2"]["frames"] = 210 * FPS
    lane = next(lane for lane in export.layout(summary).lanes if lane.logical == "sim#0")
    (first, pos1, start1, frames1), (second, pos2, start2, frames2) = lane.pieces()
    assert pos2 == pos1 + frames1
    assert start2 == pos1 + first.frames - second.position
    assert pos2 + frames2 == second.position + second.frames


# --- all at once ------------------------------------------------------------------------------


def test_export_all_writes_three_files(tmp_path, summary):
    (tmp_path / "session.json").write_text(json.dumps(summary), encoding="utf-8")
    paths = export.export_all(tmp_path)
    assert [p.name for p in paths] == ["session.edl", "session.otio", "session.fcpxml"]
    assert all(p.parent == tmp_path and p.stat().st_size > 0 for p in paths)
    document = json.loads(paths[1].read_text(encoding="utf-8"))
    url = document["tracks"]["children"][0]["children"][0]["media_references"]["DEFAULT_MEDIA"]["target_url"]
    assert url == (tmp_path / "PC-CTRL.mp4").resolve().as_uri()


def test_media_folder_can_be_given(tmp_path, summary):
    media = tmp_path / "media"
    export.export_otio(summary, tmp_path / "out.otio", media_dir=media)
    root = ET.parse(export.export_fcpxml(summary, tmp_path / "out.fcpxml", media_dir=media)).getroot()  # noqa: S314
    assert all(rep.get("src").startswith(media.resolve().as_uri()) for rep in root.iter("media-rep"))
