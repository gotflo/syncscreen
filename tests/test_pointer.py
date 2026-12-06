"""Mouse pointer in the recordings (pointer.py): where it goes, how it is
drawn without touching images already handed out, and the setting that hides it."""
from __future__ import annotations

import ctypes
import json
import sys

import numpy as np
import pytest

from conftest import build_web_env, json_body, station_info
from syncscreen import capture, pointer
from syncscreen.capture import LocalStation
from syncscreen.pointer import Overlay, Pointer, place, screen_scale, visible_part

# Desktop of three screens, in physical pixels: a 1080p primary, a 4K screen on
# its right, and a screen on its left, lower down (negative x).
PRIMARY = {"index": 1, "x": 0, "y": 0, "width": 1920, "height": 1080}
RIGHT = {"index": 2, "x": 1920, "y": 0, "width": 3840, "height": 2160}
LEFT = {"index": 3, "x": -1280, "y": 200, "width": 1280, "height": 1024}


def arrow(x, y, hot=(0, 0), size=(32, 32), scale=1.0):
    return Pointer(7, x, y, *hot, *size, scale=scale)


# --- position, without any screen ------------------------------------------------------------


@pytest.mark.parametrize(("point", "monitor", "expected"), [
    ((400, 300), PRIMARY, (7, 400, 300, 32, 32)),
    ((1920 + 800, 500), RIGHT, (7, 800, 500, 32, 32)),
    ((-1000, 250), LEFT, (7, 280, 50, 32, 32)),
    ((0, 0), PRIMARY, (7, 0, 0, 32, 32)),
    ((1919, 1079), PRIMARY, (7, 1919, 1079, 32, 32)),  # last pixel: the pointer goes past the edge
    ((1920, 0), RIGHT, (7, 0, 0, 32, 32)),
])
def test_place_is_relative_to_the_screen(point, monitor, expected):
    assert place(arrow(*point), monitor) == expected


@pytest.mark.parametrize(("point", "monitor"), [
    ((1920 + 800, 500), PRIMARY),  # on the screen at the right
    ((400, 300), RIGHT),
    ((1920, 0), PRIMARY),  # first pixel of the next screen
    ((-1, 300), PRIMARY),
    ((-1000, 100), LEFT),  # left of the primary but above that screen
    ((400, 1080), PRIMARY),
])
def test_no_pointer_when_it_is_on_another_screen(point, monitor):
    assert place(arrow(*point), monitor) is None


def test_place_puts_the_hot_spot_on_the_point():
    ibeam = Pointer(9, 400, 300, 8, 9, 32, 32)
    assert place(ibeam, PRIMARY) == (9, 392, 291, 32, 32)


def test_place_resizes_for_the_scale_of_the_screen():
    # A pointer made at 100 % shown on a screen at 150 %: 48 pixels, hot spot moved too.
    assert place(arrow(1920 + 800, 500, hot=(8, 10), scale=1.5), RIGHT) == (7, 788, 485, 48, 48)
    # Made at 150 % (system scale), shown on a screen at 100 %.
    assert place(arrow(400, 300, hot=(12, 15), size=(48, 48), scale=96 / 144), PRIMARY) == (7, 392, 290, 32, 32)


@pytest.mark.parametrize(("monitor_dpi", "system_dpi", "expected"), [
    (96, 96, 1.0), (144, 96, 1.5), (96, 144, 96 / 144), (192, 96, 2.0), (0, 96, 1.0), (96, 0, 1.0),
])
def test_screen_scale(monitor_dpi, system_dpi, expected):
    assert screen_scale(monitor_dpi, system_dpi) == pytest.approx(expected)


def test_visible_part_cuts_at_the_image_edges():
    rows, cols, box_rows, box_cols = visible_part((7, 10, 20, 32, 32), 100, 100)
    assert (rows, cols, box_rows, box_cols) == (slice(20, 52), slice(10, 42), slice(0, 32), slice(0, 32))
    # Bottom right corner: only the top left of the pointer is in the image.
    rows, cols, box_rows, box_cols = visible_part((7, 90, 95, 32, 32), 100, 100)
    assert (rows, cols, box_rows, box_cols) == (slice(95, 100), slice(90, 100), slice(0, 5), slice(0, 10))
    # Hot spot near the top left corner: the top left of the pointer is cut.
    rows, cols, box_rows, box_cols = visible_part((7, -8, -9, 32, 32), 100, 100)
    assert (rows, cols, box_rows, box_cols) == (slice(0, 23), slice(0, 24), slice(9, 32), slice(8, 32))
    assert visible_part((7, 100, 0, 32, 32), 100, 100) is None
    assert visible_part((7, -32, 0, 32, 32), 100, 100) is None


# --- overlay: images handed out never change ----------------------------------------------------


class FakeSource:
    """Pointer at a fixed spot, drawn as a white box."""

    def __init__(self, spot=None, ok=True):
        self.spot = spot
        self.ok = ok
        self.located = 0
        self.drawn = []

    def locate(self, monitor):
        self.located += 1
        if isinstance(self.spot, BaseException):
            raise self.spot
        return self.spot

    def draw(self, image, spot):
        self.drawn.append(spot)
        part = visible_part(spot, image.shape[1], image.shape[0])
        if part is None or not self.ok:
            return False
        rows, cols, _, _ = part
        image[rows, cols, :3] = 255
        return True


def screen(value=0, writable=True):
    image = np.full((40, 64, 4), value, np.uint8)
    image.flags.writeable = writable
    return image


def has_box(image, x, y):
    return image[y:y + 4, x:x + 4, :3].min() == 255


def test_overlay_draws_into_a_new_screen_image():
    source = FakeSource((7, 10, 10, 4, 4))
    overlay = Overlay(PRIMARY, source)
    image = screen(5)
    shown = overlay.apply(image)
    assert shown is image and has_box(shown, 10, 10)
    assert shown[10:14, 10:14, 3].max() == 5 and (shown[:10] == 5).all()
    # The pointer leaves the still screen: a new image, with the screen pixels put back.
    source.spot = None
    clean = overlay.apply(image)
    assert clean is not image and (clean == 5).all()
    assert has_box(image, 10, 10)  # the image handed out did not change


def test_overlay_copies_an_image_it_cannot_write():
    source = FakeSource((7, 10, 10, 4, 4))
    image = screen(writable=False)
    shown = Overlay(PRIMARY, source).apply(image)
    assert shown is not image and not image.any()
    assert has_box(shown, 10, 10) and shown.sum() == 4 * 4 * 3 * 255


def test_overlay_never_changes_an_image_handed_out():
    source = FakeSource((7, 10, 10, 4, 4))
    overlay = Overlay(PRIMARY, source)
    image = screen()
    first = overlay.apply(image)
    assert overlay.apply(image) is first and len(source.drawn) == 1  # nothing changed
    before = first.copy()
    # The pointer moves on a still screen: a new image, the first one stays as it was.
    source.spot = (7, 30, 20, 4, 4)
    second = overlay.apply(image)
    assert second is not first and (first == before).all()
    assert has_box(second, 30, 20) and not second[10:14, 10:14, :3].any()
    assert overlay.apply(image) is second and len(source.drawn) == 2
    source.spot = (7, 50, 30, 4, 4)
    third = overlay.apply(image)
    assert has_box(third, 50, 30) and not third[20:24, 30:34, :3].any() and not third[10:14, 10:14, :3].any()
    assert (first == before).all() and has_box(second, 30, 20)
    # A new screen image gets the pointer drawn into it.
    fourth = overlay.apply(screen(9))
    assert has_box(fourth, 50, 30) and (fourth[:30] == 9).all() and len(source.drawn) == 4


def test_overlay_without_pointer_returns_the_screen_image():
    for source in (FakeSource(None), FakeSource(OSError("no desktop")), None,
                   FakeSource((7, 10, 10, 4, 4), ok=False), FakeSource((7, 64, 0, 4, 4))):
        image = screen(3)
        assert Overlay(PRIMARY, source).apply(image) is image and (image == 3).all()


def test_overlay_hidden_pointer_is_not_read():
    source = FakeSource((7, 10, 10, 4, 4))
    overlay = Overlay(PRIMARY, source)
    image = screen()
    assert overlay.apply(image, enabled=False) is image
    assert source.located == 0 and source.drawn == []
    assert has_box(overlay.apply(image, enabled=True), 10, 10)
    # Hidden again on a still screen: the image is clean again.
    assert not overlay.apply(image, enabled=False)[..., :3].any()


def test_screen_grabber_draws_the_pointer_unless_hidden(monkeypatch):
    source = FakeSource((7, 10, 10, 4, 4))
    monkeypatch.setattr(pointer, "system_pointer", lambda: source)
    monkeypatch.setattr(capture, "_dxcam_target", lambda x, y: None)
    monkeypatch.setattr(capture.ScreenGrabber, "_grab_mss", lambda self: screen())
    grabber = capture.ScreenGrabber({"index": 1, "x": 0, "y": 0, "width": 64, "height": 40})
    assert grabber.method == "mss" and grabber.cursor is True
    assert has_box(grabber.grab(), 10, 10)
    grabber.cursor = False
    assert not grabber.grab().any()


# --- the setting ------------------------------------------------------------------------------


@pytest.mark.ffmpeg
def test_station_records_with_or_without_the_pointer(tmp_path, ffmpeg_path, x264_only):
    station = LocalStation(tmp_path / "rec", ffmpeg_path, name="PC", synthetic=True)
    try:
        result = station.start("s1", [1], cursor=False)
        assert station.grabber(1).cursor is False
        assert result["recordings"][0]["cursor"] is False
    finally:
        station.stop()
    saved = json.loads((tmp_path / "rec" / "s1" / "PC_screen1.json").read_text(encoding="utf-8"))
    assert saved["cursor"] is False
    try:
        result = station.start("s2", [1])
        assert station.grabber(1).cursor is True and result["recordings"][0]["cursor"] is True
    finally:
        station.stop()


@pytest.fixture
def env(tmp_path, monkeypatch):
    env = build_web_env(tmp_path, monkeypatch, fake_peers=True)
    env.room_peers.answers["/api/info"] = lambda address, path, data: station_info("PC-B")
    try:
        yield env
    finally:
        env.room.close()


def post(env, path, data):
    return env.client.post(path, data=json_body(data), content_type="application/json",
                           environ_base={"REMOTE_ADDR": "127.0.0.1"})


def test_control_room_shows_the_pointer_by_default(env):
    assert env.room.cursor is True and env.room.state()["cursor"] is True


def test_cursor_setting_from_the_page(env):
    assert post(env, "/api/control/cursor", {"cursor": False}).get_json()["cursor"] is False
    assert env.room.cursor is False
    for bad in ({"cursor": "no"}, {"cursor": 0}, {}):
        response = post(env, "/api/control/cursor", bad)
        assert response.status_code == 400 and "true or false" in response.get_json()["error"]
    env.room.session = {"name": "s", "state": "recording", "cursor": False}
    try:
        response = post(env, "/api/control/cursor", {"cursor": True})
        assert response.status_code == 400 and "before recording" in response.get_json()["error"]
    finally:
        env.room.session = None
    assert env.room.cursor is False
    assert post(env, "/api/control/cursor", {"cursor": True}).get_json()["cursor"] is True


def test_cursor_setting_is_kept_on_disk(env, tmp_path):
    from syncscreen.control import ControlRoom

    peers_file = tmp_path / "peers.json"
    room = ControlRoom(env.station, env.recordings, env.room_peers, None, peers_file=peers_file, director=False)
    try:
        room.set_cursor(False)
        assert json.loads(peers_file.read_text(encoding="utf-8"))["cursor"] is False
    finally:
        room.close()
    restored = ControlRoom(env.station, env.recordings, env.room_peers, None, peers_file=peers_file, director=False)
    try:
        assert restored.cursor is False
    finally:
        restored.close()


def test_cursor_setting_goes_to_every_station(env, monkeypatch):
    local_calls = []
    monkeypatch.setattr(env.station, "start", lambda *args, **kwargs: local_calls.append(kwargs) or {})
    card = env.room.add("192.168.1.61:5000")
    env.room.set_cursor(False)
    env.room._launch("local", "s1", [1])
    env.room._launch(card["id"], "s1", [1])
    assert local_calls[-1]["cursor"] is False
    [sent] = [data for _, path, data in env.room_peers.calls if path == "/api/recording/start"]
    assert sent["cursor"] is False
    # A station joining a running session again keeps the choice of that session.
    env.room.session = {"name": "s1", "state": "recording", "cursor": True}
    try:
        env.room._launch("local", "s1", [1])
        assert local_calls[-1]["cursor"] is True
    finally:
        env.room.session = None


@pytest.mark.parametrize(("data", "expected"), [
    ({"session": "s1"}, True),  # an older controller does not send it
    ({"session": "s1", "cursor": True}, True),
    ({"session": "s1", "cursor": False}, False),
])
def test_recording_start_passes_the_setting_to_the_station(env, monkeypatch, data, expected):
    calls = []
    monkeypatch.setattr(env.station, "start", lambda *args, **kwargs: calls.append(kwargs) or {"session": "s1"})
    response = post(env, "/api/recording/start", data)
    assert response.status_code == 200, response.get_json()
    assert calls[0]["cursor"] is expected


# --- drawing with Windows -----------------------------------------------------------------------

windows = pytest.mark.skipif(sys.platform != "win32", reason="the pointer is drawn by Windows")


def system_cursor(source, idc):
    handle = int(source._api.user32.LoadCursorW(None, ctypes.c_void_p(idc)))
    return handle, source._shape_of(handle)


@windows
def test_windows_draws_the_arrow_at_its_hot_spot():
    source = pointer.WindowsPointer()
    try:
        handle, (hot_x, hot_y, width, height) = system_cursor(source, 32512)  # IDC_ARROW
        assert width >= 32 and height >= 32
        image = np.full((height + 40, width + 40, 4), 128, np.uint8)
        monitor = {"x": 0, "y": 0, "width": image.shape[1], "height": image.shape[0]}
        spot = place(Pointer(handle, 20 + hot_x, 20 + hot_y, hot_x, hot_y, width, height), monitor)
        assert spot == (handle, 20, 20, width, height)
        assert source.draw(image, spot)
        box = image[20:20 + height, 20:20 + width, :3]
        assert (box != 128).any()
        # Nothing outside the pointer box, and the alpha channel is left alone.
        outside = image.copy()
        outside[20:20 + height, 20:20 + width] = 128
        assert (outside == 128).all()
        assert (image[..., 3] == 128).all()
    finally:
        source.close()
        source.close()


@windows
def test_windows_draws_the_text_cursor_on_dark_and_light_screens():
    source = pointer.WindowsPointer()
    try:
        handle, shape = system_cursor(source, 32513)  # IDC_IBEAM, often inverts what is under it
        for background in (0, 255):
            image = np.full((64, 64, 4), background, np.uint8)
            spot = place(Pointer(handle, 32, 32, *shape), {"x": 0, "y": 0, "width": 64, "height": 64})
            assert source.draw(image, spot)
            assert (image[..., :3] != background).any(), background
    finally:
        source.close()


@windows
def test_windows_reads_the_pointer_without_error():
    source = pointer.WindowsPointer()
    found = source.read()
    assert found is None or (found.width > 0 and found.height > 0 and found.scale > 0)
    source.close()


def test_no_pointer_source_outside_windows(monkeypatch):
    monkeypatch.setattr(pointer.winutil, "IS_WINDOWS", False)
    assert pointer.system_pointer() is None
