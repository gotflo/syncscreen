"""Automatic director (director.py): activity meter, decision policy and background loop.

Everything runs on synthetic images: no screen, no network.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

import cv2
import numpy as np
import pytest

from syncscreen.director import (
    Activity,
    ActivityMeter,
    Decision,
    Director,
    DirectorLoop,
    DirectorSettings,
    MeterSettings,
    check_mode,
    to_gray,
)

W, H = 1280, 720
TASKBAR = 40
MIN_ACTIVITY = DirectorSettings().min_activity

# --- synthetic screens ------------------------------------------------------------------------


def desktop(seed: int = 1, clock: str = "10:41") -> np.ndarray:
    """A light desktop (BGRA) with a few text windows and a taskbar with a clock."""
    rng = np.random.default_rng(seed)
    frame = np.zeros((H, W, 4), dtype=np.uint8)
    frame[..., 0] = np.linspace(90, 170, W, dtype=np.uint8)[None, :]
    frame[..., 1] = np.linspace(60, 110, H, dtype=np.uint8)[:, None]
    frame[..., 2] = 70
    frame[..., 3] = 255
    for _ in range(4):
        x, y = int(rng.integers(0, W - 400)), int(rng.integers(0, H - 320))
        cv2.rectangle(frame, (x, y), (x + 380, y + 260), (245, 245, 245, 255), -1)
        for j in range(10):
            length = int(rng.integers(100, 340))
            cv2.line(frame, (x + 15, y + 25 + 22 * j), (x + 15 + length, y + 25 + 22 * j), (40, 40, 40, 255), 3)
    frame[H - TASKBAR:] = (30, 30, 30, 255)
    cv2.putText(frame, clock, (W - 90, H - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255, 255), 1,
                cv2.LINE_AA)
    return frame


BASE = desktop()


def dark_application() -> np.ndarray:
    """Another application in dark theme: a scene change from BASE."""
    frame = desktop(seed=9)
    frame[:H - TASKBAR, :, :3] = 255 - frame[:H - TASKBAR, :, :3]
    return frame


def moving_window(k: int) -> np.ndarray:
    """A textured window dragged across the desktop, 24 px per image."""
    frame = BASE.copy()
    texture = np.random.default_rng(7).integers(0, 255, (160, 240, 1), dtype=np.uint8)
    x = 100 + 24 * (k % 30)
    frame[200:360, x:x + 240, :3] = texture
    return frame


def video_window(k: int) -> np.ndarray:
    """A video playing in a 320 x 180 window."""
    frame = BASE.copy()
    blocks = np.random.default_rng(k).integers(0, 255, (9, 16, 3), dtype=np.uint8)
    frame[300:480, 600:920, :3] = cv2.resize(blocks, (320, 180), interpolation=cv2.INTER_NEAREST)
    return frame


def fullscreen_video(k: int) -> np.ndarray:
    blocks = np.random.default_rng(100 + k).integers(0, 255, (18, 32, 4), dtype=np.uint8)
    blocks[..., 3] = 255
    return cv2.resize(blocks, (W, H), interpolation=cv2.INTER_LINEAR)


def light_noise(k: int) -> np.ndarray:
    noise = np.random.default_rng(1000 + k).normal(0, 4, BASE.shape)
    return np.clip(BASE.astype(np.float64) + noise, 0, 255).astype(np.uint8)


def taskbar_clock(k: int) -> np.ndarray:
    return desktop(clock=f"{10 + k // 60:02d}:{k % 60:02d}")


def blinking_caret(k: int) -> np.ndarray:
    frame = BASE.copy()
    if k % 2:
        cv2.rectangle(frame, (300, 300), (301, 322), (0, 0, 0, 255), -1)
    return frame


def mouse_pointer(k: int) -> np.ndarray:
    frame = BASE.copy()
    x, y = 200 + 15 * k, 200 + 9 * k
    arrow = np.array([[x, y], [x, y + 19], [x + 5, y + 15], [x + 12, y + 15]], dtype=np.int32)
    cv2.fillPoly(frame, [arrow], (0, 0, 0, 255))
    return frame


def jpeg(frame: np.ndarray, width: int = 640, quality: int = 75) -> bytes:
    """Like capture.frame_to_jpeg: what ControlRoom.preview returns."""
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", cv2.cvtColor(small, cv2.COLOR_BGRA2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality])
    assert ok
    return data.tobytes()


def feed(screen: Callable[[int], np.ndarray], count: int = 12, step: float = 0.2,
         settings: MeterSettings | None = None) -> list[Activity]:
    meter = ActivityMeter(settings)
    return [meter.update(jpeg(screen(k)), k * step) for k in range(count)]


# --- ActivityMeter ------------------------------------------------------------------------------


@pytest.mark.parametrize("screen", [lambda k: BASE, light_noise, taskbar_clock, blinking_caret, mouse_pointer],
                         ids=["static", "light-noise", "taskbar-clock", "blinking-caret", "mouse-pointer"])
def test_calm_screens_score_zero(screen):
    readings = feed(screen)
    assert all(r.score == 0.0 and r.change == 0.0 and not r.scene for r in readings)


def test_taskbar_clock_ignored_even_without_the_band_mask():
    # The clock digits are smaller than the despeckle kernel and the minimum area.
    readings = feed(taskbar_clock, settings=MeterSettings(ignore_bottom=0.0))
    assert max(r.change for r in readings) == 0.0


def test_ignored_band_hides_a_large_change_at_the_bottom():
    def bottom_flash(k: int) -> np.ndarray:
        frame = BASE.copy()
        frame[H - TASKBAR:, :, :3] = 255 if k % 2 else 0
        return frame

    assert max(r.change for r in feed(bottom_flash)) == 0.0
    assert max(r.change for r in feed(bottom_flash, settings=MeterSettings(ignore_bottom=0.0))) > 0.01


@pytest.mark.parametrize("screen", [moving_window, video_window, fullscreen_video],
                         ids=["moving-window", "video-window", "fullscreen-video"])
def test_activity_is_detected(screen):
    readings = feed(screen)
    assert readings[-1].score > MIN_ACTIVITY
    assert not any(r.scene for r in readings), "continuous motion is not a scene change"


def test_activity_levels_are_ordered():
    window = feed(moving_window)[-1].score
    video = feed(video_window)[-1].score
    full = feed(fullscreen_video)[-1].score
    assert MIN_ACTIVITY < window < video < full <= 1.0


def test_scene_change_is_a_strong_event():
    screens = [BASE] * 5 + [dark_application()] * 5
    readings = feed(lambda k: screens[k], count=10)
    scenes = [k for k, r in enumerate(readings) if r.scene]
    assert scenes == [5]
    assert readings[5].change > 0.9
    assert readings[5].score > MIN_ACTIVITY
    assert readings[-1].change == 0.0


def test_first_comparison_is_never_a_scene_change():
    # No baseline yet: the meter cannot tell a cut from a screen that was already busy.
    readings = feed(lambda k: BASE if k == 0 else dark_application(), count=3)
    assert not any(r.scene for r in readings)


def test_activity_rises_fast_and_falls_slowly():
    meter = ActivityMeter()
    t = 0.0
    for k in range(25):  # 5 s of activity: the score settles at the change level
        meter.update(jpeg(video_window(k)), t)
        t += 0.2
    level = meter.last.change
    assert meter.activity == pytest.approx(level, rel=0.2)
    rising = ActivityMeter()
    rising.update(jpeg(BASE), 0.0)
    rising.update(jpeg(video_window(1)), 0.2)
    rising.update(jpeg(video_window(2)), 0.4)
    assert rising.activity > 0.7 * level  # 0.4 s to reach most of the level
    peak = meter.activity
    meter.update(jpeg(BASE), t)  # the video stops: one last change, then still
    for _ in range(2):
        t += 0.2
        meter.update(jpeg(BASE), t)
    assert meter.activity > 0.6 * peak  # 0.4 s of pause later, still clearly active
    for _ in range(30):
        t += 0.2
        meter.update(jpeg(BASE), t)
    assert meter.activity < 0.05 * peak


def test_gap_starts_a_new_reference():
    meter = ActivityMeter()
    meter.update(jpeg(BASE), 0.0)
    meter.update(jpeg(BASE), 0.2)
    after_gap = meter.update(jpeg(dark_application()), 10.0)  # station unreachable for 10 s
    assert not after_gap.scene and after_gap.change == 0.0
    assert meter.update(jpeg(dark_application()), 10.2).change == 0.0


def test_meter_accepts_jpeg_bgr_bgra_and_gray():
    bgra = moving_window(3)
    bgr = cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)
    gray = cv2.cvtColor(bgra, cv2.COLOR_BGRA2GRAY)
    reference = to_gray(bgra)
    assert reference.shape == (90, 160) and reference.dtype == np.uint8
    for frame in (jpeg(bgra), bgr, gray, bytearray(jpeg(bgra))):
        assert np.abs(to_gray(frame).astype(int) - reference.astype(int)).mean() < 4
    meter = ActivityMeter()
    meter.update(BASE, 0.0)
    assert meter.update(moving_window(3), 0.2).change > 0.0


@pytest.mark.parametrize("bad", [b"not a jpeg", np.zeros((0, 0, 3), np.uint8), np.zeros((4, 4, 5), np.uint8)])
def test_meter_rejects_unreadable_images(bad):
    with pytest.raises(ValueError):
        ActivityMeter().update(bad, 0.0)


def test_meter_settings_are_checked():
    with pytest.raises(ValueError):
        MeterSettings(ignore_top=0.5, ignore_bottom=0.5)
    with pytest.raises(ValueError):
        MeterSettings(rise=0)


# --- Director -------------------------------------------------------------------------------------

Schedule = Callable[[float], dict[str, Activity | float]]


def simulate(director: Director, schedule: Schedule, shown: str = "A", start: float = 0.0, end: float = 10.0,
             step: float = 0.2, apply: bool = True) -> tuple[list[tuple[float, Decision]], str]:
    """Tick the director with a fake clock. In auto mode the decisions are applied."""
    decisions = []
    for k in range(round((end - start) / step) + 1):
        t = round(start + k * step, 6)
        decision = director.decide(schedule(t), shown, t)
        if decision is not None:
            decisions.append((t, decision))
            if apply and director.mode == "auto":
                shown = decision.station
    return decisions, shown


def on_air_long_ago(director: Director, shown: str = "A") -> Director:
    """The shown station has been on air for a while: min_on_air does not interfere."""
    director.decide({}, shown, -100.0)
    return director


def test_off_mode_never_decides():
    director = Director(mode="off")
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": Activity(0.5, scene=True, change=1.0)})
    assert decisions == []


def test_calm_stations_keep_the_shown_one():
    director = Director(mode="auto")
    decisions, shown = simulate(director, lambda t: {"A": 0.0, "B": 0.004, "C": 0.002}, end=30)
    assert decisions == [] and shown == "A"


def test_minimum_time_on_air():
    director = Director(mode="auto")
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.05})
    assert decisions[0][0] == pytest.approx(3.0)
    assert decisions[0][1].station == "B" and decisions[0][1].kind == "activity"


def test_minimum_time_on_air_applies_after_each_switch():
    director = on_air_long_ago(Director(mode="auto"))
    # B, then C a little later, each clearly more active than what is shown.
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.05, "C": 0.0 if t < 1 else 0.2})
    times = [t for t, _ in decisions]
    assert [d.station for _, d in decisions] == ["B", "C"]
    assert times[0] == pytest.approx(0.6)
    assert times[1] - times[0] >= 3.0 - 1e-9


def test_confirmation_time():
    director = on_air_long_ago(Director(mode="auto"))
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.05})
    assert decisions[0][0] == pytest.approx(0.6)


def test_short_burst_does_not_switch():
    director = on_air_long_ago(Director(mode="auto"))
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.05 if 2.0 <= t <= 2.4 else 0.0})
    assert decisions == []


def test_hysteresis():
    director = on_air_long_ago(Director(mode="auto"))
    decisions, _ = simulate(director, lambda t: {"A": 0.10, "B": 0.14}, end=20)
    assert decisions == []
    decisions, _ = simulate(director, lambda t: {"A": 0.10, "B": 0.16}, start=20, end=30)
    assert [d.station for _, d in decisions] == ["B"]


def test_two_equally_busy_stations_do_not_alternate():
    director = Director(mode="auto")
    rng = np.random.default_rng(3)
    decisions, _ = simulate(director, lambda t: {"A": 0.1 + 0.02 * rng.random(), "B": 0.1 + 0.02 * rng.random()},
                            end=60)
    assert decisions == []


def test_absolute_threshold():
    director = on_air_long_ago(Director(mode="auto"))
    assert simulate(director, lambda t: {"A": 0.0, "B": 0.004})[0] == []
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.006}, start=10, end=12)
    assert [d.station for _, d in decisions] == ["B"]


def test_most_active_candidate_wins():
    director = on_air_long_ago(Director(mode="auto"))
    decisions, _ = simulate(director, lambda t: {"A": 0.01, "B": 0.05, "C": 0.3})
    assert decisions[0][1].station == "C"


def test_scene_change_switches_at_once_without_margin():
    director = on_air_long_ago(Director(mode="auto"))

    def schedule(t: float) -> dict[str, Activity | float]:
        return {"A": 0.2, "B": Activity(0.15, scene=abs(t - 5.0) < 1e-6, change=0.95)}

    decisions, _ = simulate(director, schedule)
    assert len(decisions) == 1
    t, decision = decisions[0]
    assert t == pytest.approx(5.0)
    assert decision.station == "B" and decision.kind == "scene"
    assert decision.confidence > 0.9


def test_scene_change_waits_for_minimum_time_on_air():
    director = Director(mode="auto")

    def schedule(t: float) -> dict[str, Activity | float]:
        return {"A": 0.3, "B": Activity(0.1, scene=abs(t - 2.4) < 1e-6, change=0.8)}

    decisions, _ = simulate(director, schedule)
    assert [(round(t, 1), d.station, d.kind) for t, d in decisions] == [(3.0, "B", "scene"), (6.0, "A", "activity")]


def test_old_scene_change_is_forgotten():
    director = Director(mode="auto")

    def schedule(t: float) -> dict[str, Activity | float]:
        return {"A": 0.3, "B": Activity(0.1, scene=abs(t - 1.0) < 1e-6, change=0.8)}

    assert simulate(director, schedule)[0] == []


def test_scene_change_on_a_calm_station_is_ignored():
    director = on_air_long_ago(Director(mode="auto"))
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": Activity(0.001, scene=True, change=0.9)})
    assert decisions == []


def test_manual_switch_silences_the_director():
    director = on_air_long_ago(Director(mode="auto"))
    director.note_manual_switch("A", at=0.0)
    assert director.status(now=0.0)["hold_s"] == 10.0
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.2}, end=15)
    assert decisions[0][0] == pytest.approx(10.0)


def test_unexpected_change_of_the_shown_station_is_a_manual_switch():
    director = on_air_long_ago(Director(mode="auto"))
    assert director.decide({"A": 0.0, "B": 0.2, "C": 0.0}, "C", 0.0) is None
    assert director.status(now=0.0)["hold_s"] == 10.0
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.2, "C": 0.0}, shown="C", start=0.2, end=15)
    assert decisions[0][0] == pytest.approx(10.0) and decisions[0][1].station == "B"


def test_failed_auto_switch_is_retried_without_manual_hold():
    director = on_air_long_ago(Director(mode="auto"))
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.2}, end=5, apply=False)
    status = director.status(now=5.0)
    assert status["shown"] == "A" and status["hold_s"] == 0.0
    assert [round(t, 1) for t, _ in decisions] == [0.6, 3.6]


def test_suggest_mode_proposes_without_switching():
    director = on_air_long_ago(Director(mode="suggest"))
    decisions, shown = simulate(director, lambda t: {"A": 0.0, "B": 0.2}, end=3)
    assert shown == "A" and director.status(now=3.0)["shown"] == "A"
    assert decisions[0][0] == pytest.approx(0.6)
    assert {d.station for _, d in decisions} == {"B"}
    assert len(decisions) == 13  # proposed at every tick from 0.6 s to 3 s
    assert len({d.at for _, d in decisions}) == 1  # the same proposal, kept
    assert director.suggestion is not None and director.suggestion.station == "B"


def test_accepting_a_suggestion_is_not_a_takeover():
    director = on_air_long_ago(Director(mode="suggest"))
    simulate(director, lambda t: {"A": 0.0, "B": 0.2}, end=1)
    assert director.decide({"A": 0.0, "B": 0.2}, "B", 1.2) is None  # the operator took it
    status = director.status(now=1.2)
    assert status["hold_s"] == 0.0 and status["on_air_s"] == 0.0 and status["suggestion"] is None


def test_rejecting_a_suggestion_silences_the_director():
    director = on_air_long_ago(Director(mode="suggest"))
    simulate(director, lambda t: {"A": 0.0, "B": 0.2, "C": 0.0}, end=1)
    director.note_manual_switch("C", at=1.2)
    assert director.suggestion is None
    assert director.status(now=1.2)["hold_s"] == 10.0
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.2, "C": 0.0}, shown="C", start=1.4, end=12)
    assert decisions[0][0] == pytest.approx(11.2)  # in suggest mode too


def test_suggestion_lingers_then_disappears():
    director = on_air_long_ago(Director(mode="suggest"))
    decisions, _ = simulate(director, lambda t: {"A": 0.0, "B": 0.2 if t <= 2.0 else 0.0}, end=8)
    times = [t for t, _ in decisions]
    assert times[0] == pytest.approx(0.6)
    assert times[-1] == pytest.approx(5.0)  # reason gone at 2.2 s, kept 3 s for the operator


def test_mode_change_clears_pending_work():
    director = on_air_long_ago(Director(mode="suggest"))
    simulate(director, lambda t: {"A": 0.0, "B": 0.2}, end=1)
    director.mode = "auto"
    assert director.suggestion is None and director.status(now=1.0)["candidates"] == {}
    with pytest.raises(ValueError):
        director.mode = "manual"


def test_decision_content():
    director = on_air_long_ago(Director(mode="auto"))
    decisions, _ = simulate(director, lambda t: {"A": 0.01, "B": 0.03})
    decision = decisions[0][1]
    assert 0.5 <= decision.confidence <= 1.0
    assert "B" in decision.reason and "A" in decision.reason
    assert set(decision.as_dict()) == {"station", "reason", "confidence", "kind", "at"}
    stronger = on_air_long_ago(Director(mode="auto"))
    assert simulate(stronger, lambda t: {"A": 0.01, "B": 0.3})[0][0][1].confidence > decision.confidence


def test_decide_accepts_scores_tuples_and_activities():
    director = on_air_long_ago(Director(mode="auto"))
    for t in (0.0, 0.2, 0.4):
        assert director.decide({"A": 0, "B": (0.2, False, 0.2), "C": Activity(0.1)}, "A", t) is None
    assert director.decide({"A": 0, "B": (0.2, False, 0.2), "C": Activity(0.1)}, "A", 0.6).station == "B"


def test_director_uses_the_injected_clock():
    now = [100.0]
    director = Director(mode="auto", clock=lambda: now[0])
    director.decide({"A": 0.0, "B": 0.2}, "A")
    now[0] = 102.9
    assert director.decide({"A": 0.0, "B": 0.2}, "A") is None
    now[0] = 103.0
    assert director.decide({"A": 0.0, "B": 0.2}, "A").station == "B"
    director.note_manual_switch("A")
    assert director.status()["hold_s"] == 10.0


def test_settings_validation_and_update():
    with pytest.raises(ValueError):
        DirectorSettings(hysteresis=0.9)
    with pytest.raises(ValueError):
        DirectorSettings(min_on_air=-1)
    director = Director()
    assert director.update_settings(min_on_air=5, confirm="0.4").min_on_air == 5.0
    assert director.settings.confirm == 0.4
    with pytest.raises(ValueError):
        director.update_settings(speed=3)
    with pytest.raises(ValueError):
        director.update_settings(confirm="soon")
    with pytest.raises(ValueError):
        check_mode("manual")
    assert set(DirectorSettings().as_dict()) == {"min_on_air", "hysteresis", "min_activity", "confirm",
                                                 "scene_memory", "manual_hold", "suggestion_linger"}


# --- DirectorLoop ----------------------------------------------------------------------------------


class FakeClock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeRoom:
    """Stations seen through previews, like ControlRoom.preview and ControlRoom.switch."""

    def __init__(self, screens: dict[str, Callable[[int], np.ndarray]], shown: str = "A", frames: int = 30):
        self.previews = {i: [jpeg(screen(k)) for k in range(frames)] for i, screen in screens.items()}
        self.counts = dict.fromkeys(screens, 0)
        self.shown = shown
        self.switches: list[str] = []
        self.broken: set[str] = set()
        self.lock = threading.Lock()

    def ids(self) -> list[str]:
        return list(self.previews)

    def preview(self, station_id: str) -> bytes:
        if station_id in self.broken:
            raise ConnectionError(f"{station_id} unreachable")
        with self.lock:
            k = self.counts[station_id]
            self.counts[station_id] += 1
        previews = self.previews[station_id]
        return previews[k % len(previews)]

    def switch(self, station_id: str) -> None:
        self.switches.append(station_id)
        self.shown = station_id


def make_loop(room: FakeRoom, mode: str = "auto", clock: FakeClock | None = None,
              settings: DirectorSettings | None = None, **kwargs) -> DirectorLoop:
    clock = clock or FakeClock()
    director = Director(settings, mode=mode, clock=clock)
    return DirectorLoop(room.preview, room.switch, room.ids, lambda: room.shown, director=director, clock=clock,
                        **kwargs)


def run_ticks(loop: DirectorLoop, clock: FakeClock, count: int, step: float = 0.2) -> list[Decision]:
    decisions = []
    for _ in range(count):
        decision = loop.tick()
        if decision is not None:
            decisions.append(decision)
        clock.t += step
    return decisions


STILL = {"A": lambda k: BASE, "C": taskbar_clock, "D": blinking_caret}


def test_loop_switches_to_the_active_station():
    room = FakeRoom(STILL | {"B": moving_window})
    clock = FakeClock()
    loop = make_loop(room, clock=clock)
    run_ticks(loop, clock, 25)
    assert room.switches == ["B"]
    assert loop.last_decision is not None and loop.last_decision.kind == "activity"
    assert loop.last_decision.at == pytest.approx(1000.0 + 3.0, abs=0.21)  # after the minimum time on air
    state = loop.state()
    assert state["stations"]["B"]["score"] > MIN_ACTIVITY
    assert all(state["stations"][i]["score"] == 0.0 for i in ("A", "C", "D"))
    assert state["last_decision"]["station"] == "B" and state["mode"] == "auto"


def test_loop_cuts_to_a_scene_change():
    scenes = [BASE] * 20 + [dark_application()] * 10
    room = FakeRoom({"A": video_window, "B": lambda k: scenes[k]}, frames=30)
    clock = FakeClock()
    loop = make_loop(room, clock=clock)
    run_ticks(loop, clock, 26)
    assert room.switches == ["B"]
    assert loop.last_decision.kind == "scene"


def test_loop_suggest_mode_publishes_without_switching():
    room = FakeRoom(STILL | {"B": video_window})
    clock = FakeClock()
    changes = []
    loop = make_loop(room, mode="suggest", clock=clock, on_change=lambda: changes.append(loop.suggestion))
    run_ticks(loop, clock, 25)
    assert room.switches == []
    assert loop.suggestion is not None and loop.suggestion.station == "B"
    assert loop.state()["suggestion"]["station"] == "B"
    assert len(changes) == 1  # the interface is told once, not at every tick


def test_loop_off_mode_fetches_nothing():
    room = FakeRoom(STILL | {"B": video_window})
    clock = FakeClock()
    loop = make_loop(room, mode="off", clock=clock)
    run_ticks(loop, clock, 20)
    assert sum(room.counts.values()) == 0 and room.switches == []
    loop.mode = "auto"
    run_ticks(loop, clock, 20)
    assert room.switches == ["B"]


def test_loop_survives_unreachable_and_broken_stations():
    room = FakeRoom(STILL | {"B": video_window, "E": lambda k: BASE})
    room.broken.add("C")
    room.previews["E"] = [b"garbage"]
    clock = FakeClock()
    loop = make_loop(room, clock=clock)
    run_ticks(loop, clock, 25)
    assert room.switches == ["B"]
    assert "unreachable" in loop.errors["C"]
    assert "bad preview" in loop.errors["E"]
    state = loop.state()
    assert state["stations"]["C"]["error"] and state["stations"]["C"]["score"] is None
    room.broken.clear()
    run_ticks(loop, clock, 3)
    assert "C" not in loop.errors


def test_loop_survives_failing_callbacks():
    room = FakeRoom(STILL | {"B": video_window})
    clock = FakeClock()

    def broken_switch(station_id: str) -> None:
        raise RuntimeError("control room busy")

    def broken_notify() -> None:
        raise RuntimeError("interface gone")

    director = Director(mode="auto", clock=clock)
    loop = DirectorLoop(room.preview, broken_switch, room.ids, lambda: room.shown, director=director, clock=clock,
                        on_change=broken_notify)
    decisions = run_ticks(loop, clock, 25)
    assert decisions and "control room busy" in loop.last_error
    assert director.status()["hold_s"] == 0.0  # a failed switch is not a human takeover

    def broken_list() -> list[str]:
        raise OSError("no stations")

    loop = DirectorLoop(room.preview, room.switch, broken_list, lambda: room.shown, director=director, clock=clock)
    assert loop.tick() is None and "no stations" in loop.last_error


def test_loop_does_not_wait_for_a_slow_station():
    room = FakeRoom(STILL | {"B": video_window})
    release = threading.Event()
    fast_preview = room.preview

    def preview(station_id: str) -> bytes:
        if station_id == "D":
            release.wait(5)
        return fast_preview(station_id)

    clock = FakeClock()
    loop = DirectorLoop(preview, room.switch, room.ids, lambda: room.shown,
                        director=Director(mode="auto", clock=clock), clock=clock, fetch_budget=0.05)
    try:
        started = time.perf_counter()
        run_ticks(loop, clock, 25)
        assert (time.perf_counter() - started) / 25 < 0.15
        assert room.switches == ["B"]
        assert "D" not in loop.state()["stations"]
    finally:
        release.set()
    time.sleep(0.05)
    run_ticks(loop, clock, 2)
    assert "D" in loop.state()["stations"]


def test_switch_reported_back_by_the_room_is_not_a_takeover():
    room = FakeRoom(STILL | {"B": video_window})
    clock = FakeClock()
    director = Director(mode="auto", clock=clock)
    loop = DirectorLoop(room.preview, lambda i: (room.switch(i), loop.note_manual_switch(i)), room.ids,
                        lambda: room.shown, director=director, clock=clock)
    run_ticks(loop, clock, 25)
    assert room.switches == ["B"] and director.status()["hold_s"] == 0.0


def test_loop_note_manual_switch_silences_the_director():
    room = FakeRoom(STILL | {"B": video_window})
    clock = FakeClock()
    loop = make_loop(room, clock=clock)
    run_ticks(loop, clock, 5)
    room.shown = "C"
    loop.note_manual_switch("C")
    assert loop.state()["hold_s"] == 10.0
    run_ticks(loop, clock, 45)  # 9 s
    assert room.switches == []
    run_ticks(loop, clock, 10)
    assert room.switches == ["B"]


def test_loop_thread_starts_and_stops_cleanly():
    room = FakeRoom(STILL | {"B": video_window})
    fast = DirectorSettings(min_on_air=0.3, confirm=0.1)
    loop = DirectorLoop(room.preview, room.switch, room.ids, lambda: room.shown,
                        director=Director(fast, mode="auto"), period=0.05)
    assert loop.stop() is True  # stopping before starting is harmless
    loop.start()
    loop.start()  # a second start does not launch a second thread
    try:
        deadline = time.monotonic() + 5
        while not room.switches and time.monotonic() < deadline:
            time.sleep(0.02)
        assert room.switches == ["B"]
        assert loop.running
    finally:
        assert loop.stop() is True
    assert not loop.running
    ticks = loop.ticks
    time.sleep(0.2)
    assert loop.ticks == ticks
    assert loop.stop() is True
    assert loop.state()["running"] is False


def test_loop_stops_promptly_while_a_fetch_hangs():
    hang = threading.Event()

    def preview(station_id: str) -> bytes:
        hang.wait(10)
        return jpeg(BASE)

    loop = DirectorLoop(preview, lambda i: None, lambda: ["A", "B"], lambda: "A",
                        director=Director(mode="auto"), period=0.05)
    loop.start()
    time.sleep(0.2)
    started = time.perf_counter()
    try:
        assert loop.stop() is True
        assert time.perf_counter() - started < 1.0
    finally:
        hang.set()


def test_decision_latency_under_100_ms_for_four_stations():
    screens = {"A": video_window, "B": moving_window, "C": fullscreen_video, "D": light_noise}
    room = FakeRoom(screens, frames=10)
    clock = FakeClock()
    loop = make_loop(room, clock=clock)
    run_ticks(loop, clock, 30)
    state = loop.state()
    assert len(state["stations"]) == 4
    assert state["latency_max_ms"] < 100
    assert state["tick_ms"] < 100


def test_decision_latency_with_full_size_frames():
    # Raw 1080p BGRA frames instead of JPEG previews: the meter reduces them itself.
    frames = {i: [cv2.resize(screen(k), (1920, 1080)) for k in range(4)]
              for i, screen in {"A": video_window, "B": moving_window, "C": fullscreen_video,
                                "D": light_noise}.items()}
    counts = dict.fromkeys(frames, 0)

    def preview(station_id: str) -> np.ndarray:
        counts[station_id] += 1
        return frames[station_id][counts[station_id] % 4]

    clock = FakeClock()
    loop = DirectorLoop(preview, lambda i: None, lambda: list(frames), lambda: "A",
                        director=Director(mode="auto", clock=clock), clock=clock)
    run_ticks(loop, clock, 10)
    assert loop.state()["latency_max_ms"] < 100


def test_director_decision_alone_is_far_below_a_millisecond():
    director = on_air_long_ago(Director(mode="suggest"))
    activity = {"A": Activity(0.02), "B": Activity(0.05), "C": Activity(0.3, True, 0.9), "D": Activity(0.0)}
    started = time.perf_counter()
    for k in range(1000):
        director.decide(activity, "A", k * 0.2)
    assert (time.perf_counter() - started) / 1000 < 0.001
