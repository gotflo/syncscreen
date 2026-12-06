"""Automatic director: proposes or makes switches from the activity of each screen.

Three layers, from pure to threaded:

* ``ActivityMeter`` turns successive previews of one screen into an activity
  score: the share of the screen that changed since the previous image,
  smoothed with a fast rise and a slow fall. Small parasitic changes (taskbar
  clock, blinking caret, mouse pointer, compression noise) are ignored, and a
  page that changes almost entirely at once is reported as a scene change.
* ``Director`` is the decision policy. It is pure: no thread, no network, an
  injectable clock. At each tick it receives the activity of every station and
  the station shown, and returns ``None`` or a ``Decision``.
* ``DirectorLoop`` runs both in the background: it fetches a preview of each
  station about every 200 ms, updates the meters, asks the director, then
  switches (mode ``auto``) or publishes a suggestion (mode ``suggest``).

Every station keeps its full recording, so a poor switch can be fixed after
the session. The rules aim at natural choices rather than fast ones: a
minimum time on air, a clear margin before leaving the shown screen, a short
confirmation, and silence after a human switch.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, fields, replace
from typing import Any, NamedTuple

import cv2
import numpy as np

log = logging.getLogger(__name__)

MODES = ("off", "suggest", "auto")
EPSILON = 1e-9

Clock = Callable[[], float]
Frame = bytes | bytearray | memoryview | np.ndarray


# --- Activity of one screen ---------------------------------------------------------------


class Activity(NamedTuple):
    """Activity of one station at one tick.

    ``score`` is the smoothed share of the screen that changes between two
    images (0 = still, 1 = everything changes at every image). ``scene`` is
    true on the tick where the page changed almost entirely at once. ``change``
    is the raw share that changed between the last two images.
    """

    score: float
    scene: bool = False
    change: float = 0.0


@dataclass(frozen=True)
class MeterSettings:
    """How a screen's activity is measured.

    Defaults suit desktops of 1080p or more seen through previews 320 to 640
    pixels wide, sampled about every 200 ms.
    """

    width: int = 160
    """Analysis width. 160 x 90 = 14 400 pixels: enough to see a window, a
    scroll or a video, and a frame costs well under a millisecond."""
    height: int = 90
    """Analysis height."""
    noise: int = 20
    """Gray-level difference (0-255) at or below which a pixel counts as
    unchanged. JPEG and capture noise stay under 5 levels after reduction."""
    ignore_top: float = 0.0
    """Share of the height ignored at the top (for example 0.03 for the
    macOS menu bar and its clock)."""
    ignore_bottom: float = 0.06
    """Share of the height ignored at the bottom: the Windows taskbar (48 px
    on 1080p, 4.4 %) with its clock and notification icons."""
    despeckle: int = 2
    """Side, in analysis pixels, of the morphological opening that removes
    isolated changes such as the mouse pointer or a blinking caret (they are
    smaller than one analysis pixel). 0 disables it."""
    min_area: float = 0.001
    """Changes covering less than this share of the screen count as none
    (about 45 x 45 px on a 1080p screen)."""
    rise: float = 0.25
    """Time constant (s) of the smoothing when activity grows: new activity
    shows within one or two ticks."""
    fall: float = 1.5
    """Time constant (s) when activity drops: a short pause (between two
    sentences typed, two mouse moves) does not make a screen look calm."""
    scene: float = 0.5
    """Share of the screen that must change at once for a scene change: an
    application or theme switch changes 70 to 100 %; a new page with the same
    layout, a scroll or a video window stay well below and count as activity."""
    scene_jump: float = 2.0
    """A scene change must also be this many times the activity just before,
    so a video playing continuously is not a scene change at every image. The
    first comparison after a (re)start never is one: there is no baseline."""
    max_gap: float = 2.0
    """After a longer gap between two images (station unreachable for a
    while), the new image starts a new reference instead of being compared."""

    def __post_init__(self) -> None:
        if self.width < 8 or self.height < 8:
            raise ValueError("analysis size must be at least 8 x 8")
        if not 0 <= self.noise < 255:
            raise ValueError("noise must be between 0 and 254")
        if self.ignore_top < 0 or self.ignore_bottom < 0 or self.ignore_top + self.ignore_bottom >= 0.9:
            raise ValueError("ignored bands must leave at least 10 % of the screen")
        if self.despeckle < 0 or self.min_area < 0:
            raise ValueError("despeckle and min_area must be positive")
        if self.rise <= 0 or self.fall <= 0 or self.max_gap <= 0:
            raise ValueError("time constants must be positive")
        if not 0 < self.scene <= 1 or self.scene_jump < 1:
            raise ValueError("scene must be in (0, 1] and scene_jump at least 1")


def to_gray(frame: Frame, width: int = 160, height: int = 90) -> np.ndarray:
    """Decode a JPEG (or take a gray, BGR or BGRA array) and reduce it to a
    ``height`` x ``width`` gray image."""
    if isinstance(frame, (bytes, bytearray, memoryview)):
        gray = cv2.imdecode(np.frombuffer(frame, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            raise ValueError("the preview is not a decodable image")
    else:
        image = np.asarray(frame)
        if image.size == 0 or image.ndim not in (2, 3):
            raise ValueError(f"unexpected image shape {image.shape}")
        if image.dtype != np.uint8:
            image = np.clip(image, 0, 255).astype(np.uint8)
        if image.ndim == 3 and image.shape[0] * image.shape[1] > 4 * width * height:
            # Reduce first: converting a full screen to gray costs more than reducing it.
            image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
        if image.ndim == 2:
            gray = image
        elif image.shape[2] == 4:
            gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        elif image.shape[2] == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        elif image.shape[2] == 1:
            gray = image[..., 0]
        else:
            raise ValueError(f"unexpected image shape {image.shape}")
    if gray.shape != (height, width):
        gray = cv2.resize(gray, (width, height), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(gray)


class ActivityMeter:
    """Activity of one screen, measured from its successive images.

    Not thread-safe: one meter is updated by one thread.
    """

    def __init__(self, settings: MeterSettings | None = None, clock: Clock = time.monotonic):
        self.settings = settings or MeterSettings()
        self._clock = clock
        s = self.settings
        mask = np.full((s.height, s.width), 255, dtype=np.uint8)
        top = math.ceil(s.height * s.ignore_top - EPSILON)
        bottom = math.ceil(s.height * s.ignore_bottom - EPSILON)
        mask[:top] = 0
        if bottom:
            mask[s.height - bottom:] = 0
        self._mask = mask
        self._area = max(1, int(np.count_nonzero(mask)))
        self._kernel = np.ones((s.despeckle, s.despeckle), dtype=np.uint8) if s.despeckle > 1 else None
        self._previous: np.ndarray | None = None
        self._previous_at: float | None = None
        self._compared = 0
        self.activity = 0.0
        self.last = Activity(0.0)
        self.updated_at: float | None = None
        self.frames = 0

    def reset(self) -> None:
        """Forget the reference image and the activity."""
        self._previous = self._previous_at = self.updated_at = None
        self._compared = 0
        self.activity = 0.0
        self.last = Activity(0.0)

    def changed_share(self, previous: np.ndarray, current: np.ndarray) -> float:
        """Share of the watched area that changed between two analysis images,
        after removing noise, ignored bands, isolated specks and tiny areas."""
        s = self.settings
        diff = cv2.absdiff(previous, current)
        _, changed = cv2.threshold(diff, s.noise, 255, cv2.THRESH_BINARY)
        changed = cv2.bitwise_and(changed, self._mask)
        if self._kernel is not None:
            changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, self._kernel)
        share = cv2.countNonZero(changed) / self._area
        return 0.0 if share < s.min_area else float(share)

    def update(self, frame: Frame, now: float | None = None) -> Activity:
        """Add the next image of the screen (taken at ``now``) and return the activity."""
        s = self.settings
        now = self._clock() if now is None else float(now)
        gray = to_gray(frame, s.width, s.height)
        previous, previous_at = self._previous, self._previous_at
        self._previous, self._previous_at = gray, now
        self.updated_at = now
        self.frames += 1
        if previous is None or previous_at is None:
            self._compared = 0
            self.last = Activity(self.activity)
            return self.last
        gap = now - previous_at
        if gap > s.max_gap:
            # Too old to compare: the activity fades and this image is the new reference.
            self._compared = 0
            self.activity *= math.exp(-gap / s.fall)
            self.last = Activity(self.activity)
            return self.last
        gap = max(gap, 1e-3)
        change = self.changed_share(previous, gray)
        before = self.activity
        tau = s.rise if change > before else s.fall
        self.activity = before + (1.0 - math.exp(-gap / tau)) * (change - before)
        scene = self._compared > 0 and change >= s.scene and change >= s.scene_jump * before
        self._compared += 1
        self.last = Activity(self.activity, scene, change)
        return self.last


# --- Decision policy ------------------------------------------------------------------------


@dataclass(frozen=True)
class DirectorSettings:
    """Rules of the director. Times are in seconds; scores are shares of the
    screen changing per image (see ``Activity``)."""

    min_on_air: float = 3.0
    """Minimum time a station stays shown before the director leaves it. Below
    about 3 s, viewers lose track of what they are looking at."""
    hysteresis: float = 1.5
    """Another station must be this many times more active than the shown one.
    Two stations equally busy then do not alternate."""
    min_activity: float = 0.005
    """Absolute score a station needs to be chosen (0.5 % of the screen
    changing at every image, about 100 x 100 px on 1080p). Below, the screen is
    calm: a mouse move or a few typed letters do not take the antenna."""
    confirm: float = 0.6
    """How long a station must keep the margin before the switch: a single
    burst (a menu opening and closing) does not trigger it."""
    scene_memory: float = 1.0
    """A scene change on another station is remembered this long. If the
    minimum time on air ends meanwhile, the director cuts to it at once,
    without waiting for the confirmation nor needing the margin."""
    manual_hold: float = 10.0
    """After a human switch, the director keeps quiet this long."""
    suggestion_linger: float = 3.0
    """In ``suggest`` mode, a proposal stays visible this long after its reason
    has gone, so the operator has time to read it."""

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if not isinstance(value, (int, float)) or math.isnan(value) or value < 0:
                raise ValueError(f"{f.name} must be a positive number")
        if self.hysteresis < 1:
            raise ValueError("hysteresis must be at least 1")

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


@dataclass(frozen=True)
class Decision:
    """A switch the director makes (``auto``) or proposes (``suggest``)."""

    station: str
    reason: str
    confidence: float
    """From 0 to 1: 0.5 when the rule is barely met, 1 when it is met by far."""
    kind: str
    """``"activity"`` or ``"scene"``."""
    at: float
    """Instant of the decision, on the director's clock."""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_mode(mode: str) -> str:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    return mode


def _as_activity(value: Activity | float | tuple[Any, ...]) -> Activity:
    if isinstance(value, Activity):
        return value
    if isinstance(value, tuple):
        return Activity(*value)
    return Activity(float(value))


class Director:
    """Decision policy of the automatic director. Pure and thread-safe.

    Call ``decide`` at each tick with the activity of the stations and the
    station shown. In ``auto`` mode a returned decision is assumed applied:
    if the next tick still shows the previous station, the switch is taken as
    failed and retried after ``min_on_air``. A change of the shown station that
    the director did not decide is a human switch (see ``note_manual_switch``).
    """

    def __init__(self, settings: DirectorSettings | None = None, mode: str = "off", clock: Clock = time.monotonic):
        self.settings = settings or DirectorSettings()
        self._clock = clock
        self._lock = threading.RLock()
        self._mode = check_mode(mode)
        self._started = False
        self._shown: str | None = None
        self._on_air_since = 0.0
        self._hold_until = -math.inf
        self._qualified: dict[str, float] = {}
        self._scenes: dict[str, tuple[float, float]] = {}
        self._pending: tuple[str | None, str] | None = None
        self._suggestion: Decision | None = None
        self._suggestion_seen = 0.0

    # --- configuration ---------------------------------------------------------

    @property
    def mode(self) -> str:
        return self._mode

    @mode.setter
    def mode(self, mode: str) -> None:
        self.set_mode(mode)

    def set_mode(self, mode: str) -> None:
        with self._lock:
            if check_mode(mode) != self._mode:
                self._mode = mode
                self._forget()

    def update_settings(self, **changes: float) -> DirectorSettings:
        """Change some rules, for example ``update_settings(min_on_air=5)``."""
        names = {f.name for f in fields(DirectorSettings)}
        unknown = set(changes) - names
        if unknown:
            raise ValueError("unknown setting: " + ", ".join(sorted(unknown)))
        try:
            values = {k: float(v) for k, v in changes.items()}
        except (TypeError, ValueError) as exc:
            raise ValueError("settings must be numbers") from exc
        with self._lock:
            self.settings = replace(self.settings, **values)
            return self.settings

    def reset(self) -> None:
        """Forget everything, as if the director had just been created."""
        with self._lock:
            self._started = False
            self._shown = None
            self._hold_until = -math.inf
            self._pending = None
            self._forget()

    def _forget(self) -> None:
        self._qualified.clear()
        self._scenes.clear()
        self._suggestion = None

    # --- events ------------------------------------------------------------------

    def note_manual_switch(self, station_id: str, at: float | None = None) -> None:
        """A human chose ``station_id``: the director keeps quiet for
        ``manual_hold`` seconds. In ``suggest`` mode, choosing the station
        just proposed is an acceptance, not a takeover: no silence follows."""
        with self._lock:
            self._manual(station_id, self._clock() if at is None else float(at))

    def _manual(self, station_id: str | None, at: float) -> None:
        accepted = (self._mode == "suggest" and self._suggestion is not None
                    and self._suggestion.station == station_id)
        if station_id != self._shown or not self._started:
            self._on_air_since = at
        self._started = True
        self._shown = station_id
        self._pending = None
        self._forget()
        if not accepted:
            self._hold_until = max(self._hold_until, at + self.settings.manual_hold)

    def _track_shown(self, shown: str | None, now: float) -> None:
        if not self._started:
            self._started = True
            self._shown = shown
            self._on_air_since = now
            return
        if shown == self._shown:
            self._pending = None
            return
        pending, self._pending = self._pending, None
        if pending is not None and shown == pending[0]:
            # Our switch was not applied: stay on the previous station, no manual
            # hold. The decision time still counts as on-air start, so the retry
            # waits ``min_on_air``.
            self._shown = shown
            self._forget()
            return
        self._manual(shown, now)

    # --- decision ------------------------------------------------------------------

    def decide(self, activity: Mapping[str, Activity | float | tuple[Any, ...]], shown: str | None,
               now: float | None = None) -> Decision | None:
        """One tick of the policy. ``activity`` maps station id to its
        ``Activity`` (or a bare score); stations left out are unknown this tick.

        Returns ``None`` in ``off`` mode or when nothing should change; in
        ``auto`` mode the decision to switch; in ``suggest`` mode the current
        proposal (the same one at each tick while it holds)."""
        with self._lock:
            now = self._clock() if now is None else float(now)
            readings = {str(k): _as_activity(v) for k, v in activity.items()}
            self._track_shown(shown, now)
            if self._mode == "off":
                return None
            s = self.settings
            for station_id, reading in readings.items():
                if reading.scene and station_id != self._shown:
                    self._scenes[station_id] = (now, reading.change)
            self._scenes = {k: v for k, v in self._scenes.items()
                            if now - v[0] <= s.scene_memory + EPSILON and k != self._shown}
            shown_score = readings[self._shown].score if self._shown in readings else 0.0
            need = max(s.min_activity, s.hysteresis * shown_score)
            qualified = {k for k, r in readings.items() if k != self._shown and r.score >= need}
            self._qualified = {k: self._qualified.get(k, now) for k in qualified}

            decision = None
            if now >= self._hold_until - EPSILON and now - self._on_air_since >= s.min_on_air - EPSILON:
                decision = (self._scene_decision(readings, now)
                            or self._activity_decision(readings, shown_score, now))
            if self._mode == "auto":
                if decision is not None:
                    self._pending = (self._shown, decision.station)
                    self._shown = decision.station
                    self._on_air_since = now
                    self._forget()
                return decision
            return self._suggest(decision, now)

    def _scene_decision(self, readings: dict[str, Activity], now: float) -> Decision | None:
        events = [(at, change, k) for k, (at, change) in self._scenes.items()
                  if k in readings and readings[k].score >= self.settings.min_activity]
        if not events:
            return None
        _, change, station = max(events)
        return Decision(station, f"scene change on {station} ({change:.0%} of the screen changed)",
                        round(min(1.0, 0.5 + 0.5 * change), 2), "scene", now)

    def _activity_decision(self, readings: dict[str, Activity], shown_score: float, now: float) -> Decision | None:
        s = self.settings
        ready = [(readings[k].score, k) for k, since in self._qualified.items()
                 if now - since >= s.confirm - EPSILON]
        if not ready:
            return None
        score, station = max(ready)
        margin = score / max(shown_score, s.min_activity / s.hysteresis, EPSILON)
        confidence = 0.5 + 0.25 * math.log2(max(margin / s.hysteresis, EPSILON))
        held = now - self._qualified[station]
        reason = (f"{station} is more active than {self._shown or 'the shown screen'} "
                  f"({score:.3f} vs {shown_score:.3f}) for {held:.1f} s")
        return Decision(station, reason, round(min(1.0, max(0.05, confidence)), 2), "activity", now)

    def _suggest(self, decision: Decision | None, now: float) -> Decision | None:
        current = self._suggestion
        if decision is not None:
            if current is None or current.station != decision.station or current.kind != decision.kind:
                self._suggestion = decision
            else:
                # Same proposal: refresh its reason and confidence, keep its start time.
                self._suggestion = replace(decision, at=current.at)
            self._suggestion_seen = now
        elif current is not None and now - self._suggestion_seen > self.settings.suggestion_linger + EPSILON:
            self._suggestion = None
        return self._suggestion

    # --- state ------------------------------------------------------------------------

    @property
    def suggestion(self) -> Decision | None:
        return self._suggestion

    def status(self, now: float | None = None) -> dict[str, Any]:
        """State for the interface."""
        with self._lock:
            now = self._clock() if now is None else float(now)
            return {
                "mode": self._mode,
                "shown": self._shown,
                "on_air_s": round(now - self._on_air_since, 1) if self._started else None,
                "hold_s": round(max(0.0, self._hold_until - now), 1),
                "candidates": {k: round(now - since, 1) for k, since in self._qualified.items()},
                "suggestion": self._suggestion.as_dict() if self._suggestion else None,
                "settings": self.settings.as_dict(),
            }


# --- Background loop ------------------------------------------------------------------------------


class DirectorLoop:
    """Runs the director in the background.

    About every ``period`` seconds it fetches a preview of every station in
    parallel, waits for them at most ``fetch_budget`` seconds (a slow station
    is used at a later tick, an unreachable one is left out), updates the
    meters and asks the director. In ``auto`` mode it calls ``switch``; in
    ``suggest`` mode it publishes ``suggestion``. No exception escapes: errors
    are kept per station in ``errors`` and in ``last_error``.

    Callbacks are never called with an internal lock held, so ``switch`` and
    ``on_change`` may take the control room's lock and the interface may read
    ``state()`` from under it.
    """

    def __init__(
        self,
        fetch: Callable[[str], Frame],
        switch: Callable[[str], object],
        stations: Callable[[], Iterable[str]],
        shown: Callable[[], str | None],
        *,
        director: Director | None = None,
        meter_settings: MeterSettings | None = None,
        period: float = 0.2,
        fetch_budget: float = 0.15,
        stale_after: float = 1.5,
        on_change: Callable[[], object] | None = None,
        clock: Clock = time.monotonic,
    ):
        if period <= 0 or fetch_budget < 0 or stale_after <= 0:
            raise ValueError("period and stale_after must be positive, fetch_budget not negative")
        self._fetch = fetch
        self._switch = switch
        self._stations = stations
        self._shown = shown
        self._on_change = on_change
        self._clock = clock
        self.director = director or Director(clock=clock)
        self.meter_settings = meter_settings or MeterSettings()
        self.period = period
        self.fetch_budget = fetch_budget
        self.stale_after = stale_after
        self._cond = threading.Condition()
        self._inflight: set[str] = set()
        self._results: dict[str, tuple[Frame | None, Exception | None, float]] = {}
        self._meters: dict[str, ActivityMeter] = {}
        self._readings: dict[str, Activity] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._applying: str | None = None
        self._latencies: deque[float] = deque(maxlen=100)
        self._logged: dict[str, float] = {}
        self.errors: dict[str, str] = {}
        self.suggestion: Decision | None = None
        self.last_decision: Decision | None = None
        self.last_error: str | None = None
        self.latency_ms: float | None = None
        self.fetch_ms: float | None = None
        self.tick_ms: float | None = None
        self.ticks = 0

    # --- control ------------------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def mode(self) -> str:
        return self.director.mode

    @mode.setter
    def mode(self, mode: str) -> None:
        self.set_mode(mode)

    def set_mode(self, mode: str) -> None:
        """Change the mode (``off``, ``suggest`` or ``auto``). Raises ValueError
        for an unknown mode."""
        self.director.set_mode(mode)
        self._publish(self.director.suggestion if mode == "suggest" else None, force=True)

    def update_settings(self, **changes: float) -> DirectorSettings:
        return self.director.update_settings(**changes)

    def note_manual_switch(self, station_id: str, at: float | None = None) -> None:
        """Tell the director that a human switched to ``station_id``. Calls made
        while the loop applies its own switch to that station are ignored, so
        it is harmless if ``switch`` reports back here."""
        if station_id == self._applying:
            return
        self.director.note_manual_switch(station_id, self._clock() if at is None else at)
        self._publish(self.director.suggestion if self.mode == "suggest" else None)

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="director-loop", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> bool:
        """Stop the loop. Returns True once the loop thread has ended. Previews
        still being fetched finish on their own (daemon threads)."""
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        self._publish(None)
        return not self.running

    def _run(self) -> None:
        while not self._stop.is_set():
            started = time.perf_counter()
            self.tick()
            self._stop.wait(max(0.005, self.period - (time.perf_counter() - started)))

    # --- one tick ----------------------------------------------------------------------------

    def tick(self) -> Decision | None:
        """One iteration: fetch, measure, decide, act. Never raises."""
        try:
            return self._tick()
        except Exception as exc:  # noqa: BLE001 - the loop must survive anything
            self.last_error = f"director tick failed: {exc}"
            self._log("tick", self.last_error)
            return None

    def _tick(self) -> Decision | None:
        started = time.perf_counter()
        ids = list(dict.fromkeys(str(i) for i in self._stations()))
        if self.director.mode == "off":
            # No preview is fetched; the director still follows the shown station.
            self.director.decide({}, self._shown(), self._clock())
            self._readings = {}
            self._publish(None)
            self.ticks += 1
            return None
        self._request(ids)
        results = self._collect(ids, started + self.fetch_budget)
        ready = time.perf_counter()

        fresh: dict[str, Activity] = {}
        for station_id, (frame, error, received_at) in results.items():
            if error is not None or frame is None:
                self.errors[station_id] = (str(error) or type(error).__name__) if error is not None else "no preview"
                continue
            meter = self._meters.get(station_id)
            if meter is None:
                meter = self._meters[station_id] = ActivityMeter(self.meter_settings, self._clock)
            try:
                fresh[station_id] = meter.update(frame, received_at)
            except (ValueError, TypeError, cv2.error) as exc:
                self.errors[station_id] = f"bad preview: {exc}"
                continue
            self.errors.pop(station_id, None)
        for station_id in [k for k in self._meters if k not in ids]:
            del self._meters[station_id]
        for station_id in [k for k in self.errors if k not in ids]:
            del self.errors[station_id]

        now = self._clock()
        activity: dict[str, Activity] = {}
        for station_id in ids:
            meter = self._meters.get(station_id)
            if meter is None or meter.updated_at is None or now - meter.updated_at > self.stale_after:
                continue
            # Without a new image this tick: same score, no scene event.
            activity[station_id] = fresh.get(station_id) or Activity(meter.activity)
        self._readings = activity

        # Read the shown station only now: a human switch made while the
        # previews were fetched must not be compared with an older value.
        decision = self.director.decide(activity, self._shown(), now)
        decided = time.perf_counter()
        mode = self.director.mode
        if decision is not None and mode == "auto":
            self.last_decision = decision
            self._apply(decision)
            self._publish(None, force=True)
        else:
            self._publish(decision if mode == "suggest" else None)
        self._finish(started, ready, decided)
        return decision

    def _finish(self, started: float, ready: float, decided: float) -> None:
        self.ticks += 1
        self.fetch_ms = (ready - started) * 1000
        self.latency_ms = (decided - ready) * 1000
        self.tick_ms = (time.perf_counter() - started) * 1000
        self._latencies.append(self.latency_ms)

    def _apply(self, decision: Decision) -> None:
        self._applying = decision.station
        try:
            self._switch(decision.station)
        except Exception as exc:  # noqa: BLE001 - a failed switch is retried later by the director
            self.last_error = f"switch to {decision.station} failed: {exc}"
            self._log("switch", self.last_error)
        finally:
            self._applying = None

    def _publish(self, suggestion: Decision | None, force: bool = False) -> None:
        before = self.suggestion
        self.suggestion = suggestion
        changed = (before is None) != (suggestion is None) or (
            before is not None and suggestion is not None
            and (before.station, before.kind) != (suggestion.station, suggestion.kind))
        if (changed or force) and self._on_change is not None:
            try:
                self._on_change()
            except Exception as exc:  # noqa: BLE001 - the interface must not stop the loop
                self._log("on_change", f"director on_change failed: {exc}")

    # --- previews ----------------------------------------------------------------------------

    def _request(self, ids: list[str]) -> None:
        with self._cond:
            todo = [k for k in ids if k not in self._inflight]
            self._inflight.update(todo)
        for station_id in todo:
            try:
                threading.Thread(target=self._fetch_one, args=(station_id,), name="director-fetch",
                                 daemon=True).start()
            except RuntimeError as exc:
                with self._cond:
                    self._inflight.discard(station_id)
                self.errors[station_id] = f"cannot start fetch: {exc}"

    def _fetch_one(self, station_id: str) -> None:
        frame: Frame | None = None
        error: Exception | None = None
        try:
            frame = self._fetch(station_id)
        except Exception as exc:  # noqa: BLE001 - an unreachable station is reported, not fatal
            error = exc
        try:
            received_at = self._clock()
        except Exception:  # noqa: BLE001 - a broken clock must not leave the fetch in flight
            received_at = time.monotonic()
        with self._cond:
            self._results[station_id] = (frame, error, received_at)
            self._inflight.discard(station_id)
            self._cond.notify_all()

    def _collect(self, ids: list[str], deadline: float) -> dict[str, tuple[Frame | None, Exception | None, float]]:
        with self._cond:
            while not self._stop.is_set():
                remaining = deadline - time.perf_counter()
                if remaining <= 0 or not any(k in self._inflight for k in ids):
                    break
                self._cond.wait(remaining)
            results = {k: v for k, v in self._results.items() if k in ids}
            self._results.clear()
        return results

    # --- state ----------------------------------------------------------------------------------

    def _log(self, key: str, message: str) -> None:
        now = time.monotonic()
        if now - self._logged.get(key, -math.inf) >= 30:
            self._logged[key] = now
            log.warning(message)

    def state(self) -> dict[str, Any]:
        """Everything the interface needs, JSON-ready. Lock-free and fast."""
        now = self._clock()
        status = self.director.status(now)
        readings = dict(self._readings)
        errors = dict(self.errors)
        latencies = list(self._latencies)

        def timed(decision: Decision | None) -> dict[str, Any] | None:
            if decision is None:
                return None
            return decision.as_dict() | {"age_s": round(max(0.0, now - decision.at), 1)}

        def ms(value: float | None) -> float | None:
            return None if value is None else round(value, 2)

        stations = {k: {"score": round(r.score, 4), "change": round(r.change, 4), "scene": r.scene,
                        "error": errors.get(k)} for k, r in readings.items()}
        for k, error in errors.items():
            stations.setdefault(k, {"score": None, "change": None, "scene": False, "error": error})
        return {
            "mode": status["mode"],
            "running": self.running,
            "suggestion": timed(self.suggestion),
            "last_decision": timed(self.last_decision),
            "on_air_s": status["on_air_s"],
            "hold_s": status["hold_s"],
            "candidates": status["candidates"],
            "stations": stations,
            "latency_ms": ms(self.latency_ms),
            "latency_max_ms": ms(max(latencies)) if latencies else None,
            "fetch_ms": ms(self.fetch_ms),
            "tick_ms": ms(self.tick_ms),
            "ticks": self.ticks,
            "last_error": self.last_error,
            "settings": status["settings"],
        }
