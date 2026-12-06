"""Cut list of the final video (compose.plan, compose.source_frame, compose.output_size)."""
from __future__ import annotations

import pytest

from conftest import assert_in_sync
from syncscreen import compose

FPS = 30
T0 = 1_800_000_000.0


def src(t0, t_end, frames=None, logical=None, **extra):
    data = {"t0": T0 + t0, "t_end": T0 + t_end, **extra}
    if frames is not None:
        data["frames"] = frames
    if logical is not None:
        data["logical"] = logical
    return data


def cuts(result):
    return [(s["station"], s["first_frame"], s["frames"]) for s in result["segments"]]


def assert_consistent(result):
    """Segments start at 0, follow each other without gap and fill the video."""
    position = 0
    for seg in result["segments"]:
        assert seg["first_frame"] == position
        assert seg["frames"] > 0
        assert seg["seconds"] == pytest.approx(seg["first_frame"] / result["fps"], abs=1e-3)
        position += seg["frames"]
    assert position == result["frames"]


# --- one or several sources -----------------------------------------------------------------------


def test_single_source():
    result = compose.plan({"A": src(0, 10, 300)}, [[T0, "A"]], FPS)
    assert result["start"] == T0 and result["end"] == T0 + 10
    assert result["frames"] == 300 and result["fps"] == FPS
    assert cuts(result) == [("A", 0, 300)]
    assert result["segments"][0]["source_frame"] == 0
    assert result["segments"][0]["logical"] == "A"


def test_single_source_without_switch():
    assert cuts(compose.plan({"A": src(0, 10, 300)}, [], FPS)) == [("A", 0, 300)]


def test_two_sources_with_switches():
    sources = {"A": src(0, 20, 600), "B": src(0, 20, 600)}
    switches = [[T0, "A"], [T0 + 5, "B"], [T0 + 10, "A"]]
    result = compose.plan(sources, switches, FPS)
    assert cuts(result) == [("A", 0, 150), ("B", 150, 150), ("A", 300, 300)]
    assert [s["source_frame"] for s in result["segments"]] == [0, 150, 300]
    assert_consistent(result)
    assert_in_sync(result, sources)


def test_switches_need_not_be_sorted():
    sources = {"A": src(0, 20, 600), "B": src(0, 20, 600)}
    shuffled = [[T0 + 11, "A"], [T0, "A"], [T0 + 6, "B"]]
    assert cuts(compose.plan(sources, shuffled, FPS)) == [("A", 0, 180), ("B", 180, 150), ("A", 330, 270)]


def test_switches_at_same_instant_last_one_wins():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 300), "C": src(0, 10, 300)}
    switches = [[T0, "A"], [T0 + 5, "B"], [T0 + 5, "C"]]
    assert cuts(compose.plan(sources, switches, FPS)) == [("A", 0, 150), ("C", 150, 150)]


def test_same_instant_back_to_previous_source_cancels_switch():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 300)}
    switches = [[T0, "A"], [T0 + 5, "B"], [T0 + 5, "A"]]
    assert cuts(compose.plan(sources, switches, FPS)) == [("A", 0, 300)]


def test_switch_to_same_source_ignored():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 300)}
    switches = [[T0, "A"], [T0 + 2, "A"], [T0 + 4, "B"], [T0 + 6, "B"]]
    assert cuts(compose.plan(sources, switches, FPS)) == [("A", 0, 120), ("B", 120, 180)]


def test_switch_before_start_brought_to_zero():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 300)}
    result = compose.plan(sources, [[T0 - 5, "B"], [T0 + 7, "A"]], FPS)
    assert cuts(result) == [("B", 0, 210), ("A", 210, 90)]


def test_several_switches_before_start_last_one_wins():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 300)}
    assert cuts(compose.plan(sources, [[T0 - 5, "A"], [T0 - 2, "B"]], FPS)) == [("B", 0, 300)]


def test_first_switch_after_start_covers_the_beginning():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 300)}
    assert cuts(compose.plan(sources, [[T0 + 3, "B"]], FPS)) == [("B", 0, 300)]


def test_switch_after_end_and_unknown_source_ignored():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 300)}
    assert cuts(compose.plan(sources, [[T0, "A"], [T0 + 50, "B"], [T0 + 5, "GONE"]], FPS)) == [("A", 0, 300)]


def test_no_usable_switch_shows_the_longest():
    sources = {"A": src(0, 10, 300), "B": src(0, 12, 360)}
    assert cuts(compose.plan(sources, [[T0, "GONE"]], FPS)) == [("B", 0, 360)]


# --- staggered sources: the video runs from the first start to the last end -------------------------


def test_video_runs_from_first_start_to_last_end():
    sources = {"A": src(0, 20, 600), "B": src(5, 25, 600)}
    result = compose.plan(sources, [[T0, "A"], [T0 + 10, "B"]], FPS)
    assert result["start"] == T0 and result["end"] == T0 + 25 and result["frames"] == 750
    assert cuts(result) == [("A", 0, 300), ("B", 300, 450)]
    assert result["segments"][1]["source_frame"] == 150
    assert_consistent(result)
    assert_in_sync(result, sources)


def test_source_not_yet_recording_waits_for_its_start():
    # B is asked for before it records: A stays on until B starts.
    sources = {"A": src(0, 20, 600), "B": src(5, 25, 600)}
    result = compose.plan(sources, [[T0, "B"]], FPS)
    assert cuts(result) == [("A", 0, 150), ("B", 150, 600)]
    assert result["segments"][1]["source_frame"] == 0
    assert_in_sync(result, sources)


def test_shown_source_stays_on_when_the_next_one_is_not_recording():
    sources = {"A": src(0, 60, 1800), "D": src(20, 60, 1200)}
    result = compose.plan(sources, [[T0, "A"], [T0 + 10, "D"]], FPS)
    assert cuts(result) == [("A", 0, 600), ("D", 600, 1200)]
    assert_in_sync(result, sources)


def test_early_stop_replaced_by_longest_without_shortening():
    sources = {"A": src(0, 60, 1800), "B": src(0, 30, 900)}
    result = compose.plan(sources, [[T0, "B"]], FPS)
    assert result["frames"] == 1800
    assert cuts(result) == [("B", 0, 900), ("A", 900, 900)]
    assert result["segments"][1]["source_frame"] == 900
    assert_consistent(result)
    assert_in_sync(result, sources)


def test_switch_to_stopped_source_keeps_the_shown_one():
    sources = {"A": src(0, 60, 1800), "B": src(0, 30, 900)}
    assert cuts(compose.plan(sources, [[T0, "A"], [T0 + 40, "B"]], FPS)) == [("A", 0, 1800)]


def test_early_stop_then_switch():
    sources = {"A": src(0, 60, 1800), "B": src(0, 30, 900), "C": src(0, 50, 1500)}
    result = compose.plan(sources, [[T0, "B"], [T0 + 40, "C"]], FPS)
    assert cuts(result) == [("B", 0, 900), ("A", 900, 300), ("C", 1200, 300), ("A", 1500, 300)]
    assert_consistent(result)
    assert_in_sync(result, sources)


# --- several recordings of the same screen (logical ids) ---------------------------------------------


def test_screen_removed_then_added_again():
    sources = {
        "local/A_screen1.mp4": src(0, 30, 900, logical="local#1"),
        "pc/B_screen1.mp4": src(0, 10, 300, logical="pc#1"),
        "pc/B_screen1_part2.mp4": src(20, 30, 300, logical="pc#1"),
    }
    result = compose.plan(sources, [[T0, "pc#1"]], FPS)
    assert cuts(result) == [("pc/B_screen1.mp4", 0, 300), ("local/A_screen1.mp4", 300, 300),
                            ("pc/B_screen1_part2.mp4", 600, 300)]
    assert [s["logical"] for s in result["segments"]] == ["pc#1", "local#1", "pc#1"]
    assert [s["source_frame"] for s in result["segments"]] == [0, 300, 0]
    assert_consistent(result)
    assert_in_sync(result, sources)


def test_switches_name_screens_not_files():
    sources = {"local/a.mp4": src(0, 10, 300, logical="local#1"), "pc/b.mp4": src(0, 10, 300, logical="pc#1")}
    result = compose.plan(sources, [[T0, "local#1"], [T0 + 5, "pc/b.mp4"]], FPS)
    assert cuts(result) == [("local/a.mp4", 0, 300)]


def test_two_screens_of_one_station():
    sources = {"s/x_screen1.mp4": src(0, 10, 300, logical="s#1"), "s/x_screen2.mp4": src(2, 10, 240, logical="s#2")}
    result = compose.plan(sources, [[T0, "s#1"], [T0 + 4, "s#2"], [T0 + 8, "s#1"]], FPS)
    assert cuts(result) == [("s/x_screen1.mp4", 0, 120), ("s/x_screen2.mp4", 120, 120), ("s/x_screen1.mp4", 240, 60)]
    assert [s["source_frame"] for s in result["segments"]] == [0, 60, 240]
    assert_in_sync(result, sources)


def test_disjoint_recordings_fill_the_gap():
    sources = {"A": src(0, 10, 300), "B": src(20, 30, 300)}
    result = compose.plan(sources, [[T0, "A"], [T0 + 20, "B"]], FPS)
    assert result["frames"] == 900
    assert_consistent(result)
    assert result["segments"][-1]["station"] == "B"


def test_gap_filled_by_the_next_recording_stays_in_sync():
    # B is listed first and is the nearest recording to the gap [1 s, 4 s).
    sources = {"B": src(4, 4.5, 15), "A": src(0, 3, 90)}
    result = compose.plan(sources, [[T0, "A"], [T0 + 4, "B"]], FPS)
    assert_consistent(result)
    assert_in_sync(result, sources)


# --- source frames ---------------------------------------------------------------------------------


def test_source_frame_nominal():
    source = src(0, 10, 300)
    assert compose.source_frame(source, T0, FPS) == 0
    assert compose.source_frame(source, T0 + 4, FPS) == 120


def test_source_frame_corrects_drift():
    # The station clock ran 1 % fast: 303 frames over 10 s of controller clock.
    source = src(0, 10, 303)
    assert compose.source_frame(source, T0 + 5, FPS) == round(5 * 303 / 10)
    assert compose.source_frame(source, T0 + 8, FPS) == 242  # 242.4
    assert compose.source_frame(source, T0 + 8, FPS) != 8 * FPS


@pytest.mark.parametrize("frames", [None, 0])
def test_source_frame_without_frame_count_uses_fps(frames):
    assert compose.source_frame(src(0, 10, frames), T0 + 8, FPS) == 240


def test_source_frame_zero_span_uses_fps():
    assert compose.source_frame(src(5, 5, 100), T0 + 6, FPS) == 30


def test_plan_applies_drift_correction():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 310)}
    result = compose.plan(sources, [[T0, "A"], [T0 + 6, "B"]], FPS)
    assert result["segments"][1]["source_frame"] == 186  # 6 s * 31 frames/s


def test_plan_source_frame_never_past_the_last_frame():
    sources = {"A": src(0, 10, 300), "B": src(0, 10, 200)}  # B lost frames at the end
    result = compose.plan(sources, [[T0, "A"], [T0 + 9.9, "B"]], FPS)
    assert result["segments"][-1]["source_frame"] <= 199


def test_plan_without_frame_count():
    sources = {"A": src(0, 10), "B": src(0, 10)}
    result = compose.plan(sources, [[T0, "A"], [T0 + 6, "B"]], FPS)
    assert result["segments"][1]["source_frame"] == 180


# --- errors ----------------------------------------------------------------------------------------


def test_no_source_is_an_error():
    with pytest.raises(ValueError):
        compose.plan({}, [], FPS)


def test_zero_length_recordings_are_an_error():
    with pytest.raises(ValueError, match="overlap"):
        compose.plan({"A": src(5, 5, 0), "B": src(5, 5, 0)}, [], FPS)


# --- size of the final video ---------------------------------------------------------------------------


@pytest.mark.parametrize(("sizes", "expected"), [
    ([], (1920, 1080)),
    ([(1280, 720)], (1920, 1080)),
    ([(1024, 768), (1280, 720)], (1920, 1080)),
    ([(1920, 1080)], (1920, 1080)),
    ([(2560, 1440)], (2560, 1440)),
    ([(1920, 1080), (3840, 2160)], (3840, 2160)),
    ([(5120, 2880)], (3840, 2160)),
    ([(1080, 1920)], (3414, 1920)),  # portrait: as tall as the screen, 16:9
    ([(3440, 1440)], (3442, 1936)),  # ultra-wide: the whole screen fits, without resampling
])
def test_output_size(sizes, expected):
    sources = {f"s{i}": {"width": w, "height": h} for i, (w, h) in enumerate(sizes)}
    width, height = compose.output_size(sources)
    assert (width, height) == expected
    assert width % 2 == 0 and height % 2 == 0
    assert abs(width / height - 16 / 9) < 0.01


@pytest.mark.parametrize(("source", "size", "expected"), [
    ({"width": 1920, "height": 1080}, (1920, 1080), "scale=1920:1080:flags=lanczos"),        # fits: no resampling
    ({"width": 3440, "height": 1440}, (3442, 1936), "scale=3440:1440:flags=lanczos"),
    ({"width": 1920, "height": 1080}, (3840, 2160), "force_original_aspect_ratio=decrease:flags=neighbor"),
    ({"width": 1280, "height": 720}, (3840, 2160), "flags=neighbor"),                         # x3
    ({"width": 2560, "height": 1440}, (3840, 2160), "flags=lanczos"),                         # x1.5
    ({"width": 1280, "height": 1024}, (1920, 1080), "flags=lanczos"),
    ({}, (1920, 1080), "force_original_aspect_ratio=decrease:flags=lanczos"),                  # size unknown
])
def test_scale_filter_keeps_pixels_sharp(source, size, expected):
    text = compose.scale_filter(source, *size)
    assert expected in text and text.endswith("out_color_matrix=bt709:out_range=tv")


def test_output_size_ignores_missing_sizes():
    assert compose.output_size({"a": {}, "b": {"width": None, "height": None}}) == (1920, 1080)


# --- end of the video and lost recordings ----------------------------------------------------------


def test_video_ends_at_the_stop_instant():
    # The recordings stop one after the other, after the operator pressed Stop at 10 s.
    sources = {"A": src(0, 10.2, frames=306), "B": src(0, 10.4, frames=312)}
    result = compose.plan(sources, [[T0, "A"], [T0 + 5, "B"]], FPS, stop=T0 + 10)
    assert result["frames"] == 300
    assert result["end"] == pytest.approx(T0 + 10)
    assert_consistent(result)
    assert cuts(result) == [("A", 0, 150), ("B", 150, 150)]


def test_stop_outside_the_recordings_is_ignored():
    sources = {"A": src(0, 10, frames=300)}
    assert compose.plan(sources, [], FPS, stop=T0 + 20)["frames"] == 300
    assert compose.plan(sources, [], FPS, stop=None)["frames"] == 300


def test_a_lost_station_holds_the_last_image_shown():
    # A records 0-3 s, nothing records 3-4 s, then A's second recording 4-6 s.
    sources = {"A1": src(0, 3, frames=90, logical="A"), "A2": src(4, 6, frames=60, logical="A")}
    result = compose.plan(sources, [[T0, "A"]], FPS)
    assert_consistent(result)
    # The gap continues A1 (its last image is held), A2 starts at its own first image.
    assert cuts(result) == [("A1", 0, 120), ("A2", 120, 60)]
    assert result["segments"][1]["source_frame"] == 0
