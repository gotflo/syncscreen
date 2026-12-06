"""Frame-exact assembly with ffmpeg (compose.render)."""
from __future__ import annotations

import numpy as np
import pytest

from conftest import assert_in_sync, count_frames, luma_means, make_video, video_size
from syncscreen import compose
from syncscreen.ffmpeg import final_encoder

pytestmark = pytest.mark.ffmpeg

FPS = 30
T0 = 1_800_000_000.0
SMALL = (640, 360)


def test_render_two_sources_with_one_switch(tmp_path, ffmpeg_path):
    a = make_video(tmp_path / "a.mp4", "320x240")
    b = make_video(tmp_path / "b.mp4", "256x144")
    assert count_frames(a) == 90 and count_frames(b) == 90
    sources = {
        "A": {"t0": T0, "t_end": T0 + 3, "frames": 90, "path": str(a)},
        "B": {"t0": T0 + 0.5, "t_end": T0 + 3.5, "frames": 90, "path": str(b)},
    }
    cut_plan = compose.plan(sources, [[T0, "A"], [T0 + 2, "B"]], FPS)
    assert [(s["station"], s["frames"], s["source_frame"]) for s in cut_plan["segments"]] == [
        ("A", 60, 0), ("B", 45, 45)]
    calls = []
    output = compose.render(cut_plan, sources, tmp_path / "out" / "final.mp4", ffmpeg_path,
                            progress=lambda fraction, message: calls.append((fraction, message)))
    assert output.is_file() and output.stat().st_size > 0
    assert count_frames(output) == cut_plan["frames"] == 105
    assert video_size(output) == (compose.WIDTH, compose.HEIGHT)
    assert calls and calls[-1][0] == 1.0
    assert all(0.0 <= fraction <= 1.0 for fraction, _ in calls)
    assert not (output.parent / "_segments").exists()


def test_render_custom_size_and_encoder(tmp_path, ffmpeg_path):
    a = make_video(tmp_path / "a.mp4", "320x240", seconds=1)
    sources = {"A": {"t0": T0, "t_end": T0 + 1, "frames": 30, "path": str(a)}}
    cut_plan = compose.plan(sources, [], FPS)
    output = compose.render(cut_plan, sources, tmp_path / "final.mp4", ffmpeg_path,
                            encoder=final_encoder(None, *SMALL), size=SMALL)
    assert video_size(output) == SMALL
    assert count_frames(output) == 30


def test_render_cuts_at_the_exact_frame(tmp_path, ffmpeg_path):
    """Each source frame carries its index in its brightness, so the output
    shows which source frame landed where."""
    a = make_video(tmp_path / "a.mp4", "320x240",
                   source="color=c=black:s=320x240:r=30:d=3,geq=lum='20+2*N':cb=128:cr=128")
    b = make_video(tmp_path / "b.mp4", "256x144",
                   source="color=c=black:s=256x144:r=30:d=3,geq=lum='230-2*N':cb=128:cr=128")
    assert np.allclose(luma_means(a), 20 + 2 * np.arange(90), atol=0.6)
    sources = {
        "A": {"t0": T0, "t_end": T0 + 3, "frames": 90, "path": str(a)},
        "B": {"t0": T0 + 0.5, "t_end": T0 + 3.5, "frames": 90, "path": str(b)},
    }
    cut_plan = compose.plan(sources, [[T0, "A"], [T0 + 1.2, "B"], [T0 + 2.4, "A"]], FPS)
    # A stops at 3 s: B, the only screen still recording, takes over.
    assert [(s["station"], s["first_frame"], s["frames"], s["source_frame"]) for s in cut_plan["segments"]] == [
        ("A", 0, 36, 0), ("B", 36, 36, 21), ("A", 72, 18, 72), ("B", 90, 15, 75)]
    assert_in_sync(cut_plan, sources)
    output = compose.render(cut_plan, sources, tmp_path / "final.mp4", ffmpeg_path, size=SMALL)
    expected = []
    for seg in cut_plan["segments"]:
        for k in range(seg["frames"]):
            index = seg["source_frame"] + k
            expected.append(20 + 2 * index if seg["station"] == "A" else 230 - 2 * index)
    measured = luma_means(output)
    assert len(measured) == 105
    assert np.abs(measured - np.array(expected)).max() < 0.75


def test_render_holds_last_frame_when_source_is_short(tmp_path, ffmpeg_path):
    a = make_video(tmp_path / "a.mp4", "320x240", seconds=2)  # only 60 frames
    sources = {"A": {"t0": T0, "t_end": T0 + 3, "frames": 90, "path": str(a)}}
    cut_plan = compose.plan(sources, [[T0, "A"]], FPS)
    output = compose.render(cut_plan, sources, tmp_path / "final.mp4", ffmpeg_path, size=SMALL)
    assert count_frames(output) == 90


def test_render_keeps_the_planned_length_across_a_long_gap(tmp_path, ffmpeg_path):
    a = make_video(tmp_path / "a.mp4", "320x240", seconds=1)
    b = make_video(tmp_path / "b.mp4", "320x240", seconds=1)
    sources = {"A": {"t0": T0, "t_end": T0 + 1, "frames": 30, "path": str(a)},
               "B": {"t0": T0 + 4, "t_end": T0 + 5, "frames": 30, "path": str(b)}}
    cut_plan = compose.plan(sources, [[T0, "A"], [T0 + 4, "B"]], FPS)
    assert cut_plan["frames"] == 150
    output = compose.render(cut_plan, sources, tmp_path / "final.mp4", ffmpeg_path, size=SMALL)
    assert count_frames(output) == 150


def test_render_reports_ffmpeg_failure(tmp_path, ffmpeg_path):
    bogus = tmp_path / "not_a_video.mp4"
    bogus.write_bytes(b"not a video")
    sources = {"A": {"t0": T0, "t_end": T0 + 1, "frames": 30, "path": str(bogus)}}
    cut_plan = compose.plan(sources, [[T0, "A"]], FPS)
    with pytest.raises(RuntimeError, match="segment 1"):
        compose.render(cut_plan, sources, tmp_path / "final.mp4", ffmpeg_path, size=SMALL)


# --- sound and full color ----------------------------------------------------------------------

SOUND_RATE = 48000


def make_beeps(ffmpeg, path, seconds=6, rate=SOUND_RATE):
    """A FLAC file with a beep at the start of every second of its samples."""
    import subprocess

    index = np.arange(seconds * rate)
    tone = np.where(index % rate < rate // 20, 0.5 * np.sin(2 * np.pi * 1000 * index / rate), 0.0)
    stereo = np.repeat(tone.astype(np.float32)[:, None], 2, axis=1)
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "2", "-i", "-",
                    "-c:a", "flac", "-sample_fmt", "s16", str(path)], input=stereo.tobytes(), check=True)
    return path


def sound_beeps(ffmpeg, path):
    import subprocess

    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-map", "a:0", "-f", "f32le", "-ac", "1",
                          "-ar", str(SOUND_RATE), "-"], capture_output=True, check=True).stdout
    loud = np.abs(np.frombuffer(raw, np.float32)) > 0.3
    onsets = np.flatnonzero(loud[1:] & ~loud[:-1]) + 1
    first = [0] if loud[0] else []
    found = sorted(first + [int(o) for o in onsets])
    return [o / SOUND_RATE for i, o in enumerate(found) if i == 0 or o - found[i - 1] > SOUND_RATE // 10]


def sample_count(ffmpeg, path):
    import subprocess

    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-"],
                         capture_output=True, check=True).stdout
    return len(raw) // 4


@pytest.mark.parametrize("ppm", [300, -300])
def test_fit_sound_follows_the_clock_to_the_sample(tmp_path, ffmpeg_path, ppm):
    """A sound card 300 millionths slow (or fast): one sample is doubled (or
    removed) at regular intervals, and every beep lands where the clock says."""
    path = make_beeps(ffmpeg_path, tmp_path / "beeps.flac")
    samples = 6 * SOUND_RATE
    span = samples / SOUND_RATE * (1 + ppm * 1e-6)
    sound = {"path": str(path), "t0": T0, "t_end": T0 + span, "samples": samples, "rate": SOUND_RATE}
    fitted = compose.fit_sound(sound, ffmpeg_path, tmp_path / "fitted.flac")
    assert fitted == tmp_path / "fitted.flac"
    assert abs(sample_count(ffmpeg_path, fitted) - round(span * SOUND_RATE)) <= 1
    beeps = sound_beeps(ffmpeg_path, fitted)
    assert len(beeps) == 6
    for k, beep in enumerate(beeps):
        assert abs(beep - k * (1 + ppm * 1e-6)) < 0.0002


def test_fit_sound_leaves_a_sound_in_step(tmp_path):
    sound = {"path": str(tmp_path / "s.flac"), "t0": T0, "t_end": T0 + 2.0, "samples": 2 * SOUND_RATE + 1}
    assert compose.fit_sound(sound, "ffmpeg", tmp_path / "out.flac") == tmp_path / "s.flac"
    # Far from a clock drift (here 10 %): the times are wrong, the sound is left as it is.
    sound["samples"] = int(2.2 * SOUND_RATE)
    assert compose.fit_sound(sound, "ffmpeg", tmp_path / "out.flac") == tmp_path / "s.flac"


def test_sound_filter():
    assert compose.sound_filter([], T0, 10) is None
    late = {"t0": T0 + 1.5, "rate": SOUND_RATE}
    early = {"t0": T0 - 0.25}
    one = compose.sound_filter([late], T0, 10)
    assert one == ("[1:a]aresample=48000,adelay=delays=72000S:all=1[s0];"
                   "[s0]apad=whole_dur=10.000000,atrim=end=10.000000[sound]")
    two = compose.sound_filter([late, early], T0, 10)
    assert "[2:a]aresample=48000,atrim=start=0.250000,asetpts=PTS-STARTPTS[s1]" in two
    assert "[s0][s1]amix=inputs=2:duration=longest:normalize=0,apad=whole_dur=10.000000" in two


def test_chroma_of():
    assert compose.chroma_of({}) == "420"
    assert compose.chroma_of({"a": {"chroma": "420"}, "b": {}}) == "420"
    assert compose.chroma_of({"a": {"chroma": "420"}, "b": {"chroma": "444"}}) == "444"


def test_render_mixes_the_sound_on_the_timeline(tmp_path, ffmpeg_path):
    """A sound that starts 1.5 s after the video and another one 0.25 s
    before: their beeps land where their start says, in one sound track."""
    import subprocess

    from conftest import FFPROBE

    video = make_video(tmp_path / "a.mp4", "320x240", seconds=6)
    sources = {"A": {"t0": T0, "t_end": T0 + 6, "frames": 180, "path": str(video)}}
    cut_plan = compose.plan(sources, [], FPS)
    late = make_beeps(ffmpeg_path, tmp_path / "late.flac", seconds=3)
    early = make_beeps(ffmpeg_path, tmp_path / "early.flac", seconds=2)
    sounds = [{"path": str(late), "t0": T0 + 1.5, "t_end": T0 + 4.5, "samples": 3 * SOUND_RATE},
              {"path": str(early), "t0": T0 - 0.25, "t_end": T0 + 1.75, "samples": 2 * SOUND_RATE}]
    output = compose.render(cut_plan, sources, tmp_path / "final.mp4", ffmpeg_path, sounds=sounds)
    assert count_frames(output) == 180
    beeps = sound_beeps(ffmpeg_path, output)
    assert len(beeps) == 4
    for beep, expected in zip(beeps, [0.75, 1.5, 2.5, 3.5], strict=True):
        assert abs(beep - expected) < 0.001
    if FFPROBE:
        out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "csv=p=0",
                              str(output)], capture_output=True, text=True, check=True).stdout.split()
        durations = dict(line.split(",") for line in out)
        assert float(durations["audio"]) == pytest.approx(float(durations["video"]), abs=0.03)


def test_render_in_full_color(tmp_path, ffmpeg_path):
    import subprocess

    from conftest import FFPROBE

    if not FFPROBE:
        pytest.skip("ffprobe not found")
    a = make_video(tmp_path / "a.mp4", "320x240", seconds=1)
    sources = {"A": {"t0": T0, "t_end": T0 + 1, "frames": 30, "path": str(a), "chroma": "444"}}
    cut_plan = compose.plan(sources, [], FPS)
    chroma = compose.chroma_of(sources)
    output = compose.render(cut_plan, sources, tmp_path / "final.mp4", ffmpeg_path,
                            encoder=final_encoder("libx264", *SMALL, chroma=chroma), size=SMALL, chroma=chroma)
    pixels = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                             "stream=pix_fmt,profile", "-of", "csv=p=0", str(output)],
                            capture_output=True, text=True, check=True).stdout.strip()
    assert pixels.startswith("High 4:4:4") and pixels.endswith("yuv444p")
    assert count_frames(output) == 30
