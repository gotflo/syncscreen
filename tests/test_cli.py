"""Command line (cli.py)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from syncscreen import __version__, cli
from syncscreen.ffmpeg import final_encoder


def test_version(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])
    assert excinfo.value.code == 0
    assert capsys.readouterr().out.strip() == f"SyncScreen {__version__}"


def test_serve_defaults():
    args = cli.build_parser().parse_args(["serve"])
    assert args.command == "serve"
    assert args.port == 5000 and args.host == "0.0.0.0"
    assert args.name is None and args.data_dir is None
    assert args.synthetic is False and args.no_browser is False and args.log_level == "INFO"


def test_serve_options():
    args = cli.build_parser().parse_args(["serve", "--port", "6001", "--name", "PC-SIM", "--data-dir", "x",
                                          "--synthetic", "--no-browser", "--host", "127.0.0.1"])
    assert (args.port, args.name, args.data_dir, args.synthetic, args.no_browser, args.host) == (
        6001, "PC-SIM", Path("x"), True, True, "127.0.0.1")


@pytest.mark.parametrize(("argv", "port"), [
    ([], 5000), (["--port", "6002"], 6002), (["serve", "--port", "6003"], 6003)])
def test_main_runs_serve_by_default(monkeypatch, argv, port):
    seen = []
    monkeypatch.setattr(cli, "serve", lambda args: seen.append(args) or 0)
    assert cli.main(argv) == 0
    assert seen[0].command == "serve" and seen[0].port == port


def test_main_compose_dispatch(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "recompose", lambda args: seen.append(args) or 0)
    assert cli.main(["compose", "some/folder", "--switches", "0:local"]) == 0
    assert seen[0].session == Path("some/folder") and seen[0].output == "final.mp4"


def test_main_uses_sys_argv(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "serve", lambda args: seen.append(args) or 0)
    monkeypatch.setattr("sys.argv", ["syncscreen", "--port", "6100"])
    assert cli.main() == 0 and seen[0].port == 6100


def test_default_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("SYNCSCREEN_HOME", str(tmp_path))
    assert cli.default_data_dir() == tmp_path
    monkeypatch.delenv("SYNCSCREEN_HOME")
    assert cli.default_data_dir() == Path.home() / "SyncScreen"


def test_parse_switches_by_name_or_id():
    sources = {"local": {"name": "PC-A"}, "10.0.0.2:5000": {"name": "PC-B"}}
    switches = cli.parse_switches("0:PC-A, 95.5:PC-B ,100:local", 1000.0, sources)
    assert switches == [[1000.0, "local"], [1095.5, "10.0.0.2:5000"], [1100.0, "local"]]


def test_parse_switches_station_id_with_port():
    sources = {"10.0.0.2:5000": {"name": "PC-B"}}
    assert cli.parse_switches("3:10.0.0.2:5000", 0.0, sources) == [[3.0, "10.0.0.2:5000"]]


def test_parse_switches_unknown_screen():
    with pytest.raises(SystemExit, match="Unknown screen: NOBODY"):
        cli.parse_switches("0:NOBODY", 0.0, {"local": {"name": "PC-A"}})


B = "10.0.0.2:5000"
SOURCES = {
    "local/PC-A_screen1.mp4": {"name": "PC-A", "label": "PC-A screen 1", "station_id": "local",
                               "logical": "local#1", "monitor": 1},
    "local/PC-A_screen2.mp4": {"name": "PC-A", "label": "PC-A screen 2", "station_id": "local",
                               "logical": "local#2", "monitor": 2},
    f"{B}/PC-B_screen1.mp4": {"name": "PC-B", "label": "PC-B", "station_id": B, "logical": f"{B}#1", "monitor": 1},
    f"{B}/PC-B_screen1_part2.mp4": {"name": "PC-B", "label": "PC-B", "station_id": B, "logical": f"{B}#1",
                                    "monitor": 1},
}


def test_source_names_of_several_screens():
    names = cli.source_names(SOURCES)
    assert names["local#2"] == names["PC-A#2"] == names["PC-A screen 2"] == "local#2"
    # A station alone, by id or by name, means its first screen.
    assert names["local"] == names["PC-A"] == names["PC-A#1"] == "local#1"
    assert names[B] == names["PC-B"] == names["PC-B#1"] == f"{B}#1"
    assert set(names.values()) == {"local#1", "local#2", f"{B}#1"}


def test_parse_switches_names_screens():
    text = "0:PC-A, 10:PC-A#2, 20.5:PC-B, 30:local#2, 40:PC-A screen 1, 50:10.0.0.2:5000"
    assert cli.parse_switches(text, 1000.0, SOURCES) == [
        [1000.0, "local#1"], [1010.0, "local#2"], [1020.5, f"{B}#1"], [1030.0, "local#2"],
        [1040.0, "local#1"], [1050.0, f"{B}#1"]]
    with pytest.raises(SystemExit, match="Unknown screen: PC-B#2"):
        cli.parse_switches("0:PC-B#2", 0.0, SOURCES)


def test_recompose_without_sources(tmp_path):
    (tmp_path / "session.json").write_text(json.dumps({"fps": 30, "sources": {}}), encoding="utf-8")
    with pytest.raises(SystemExit, match="no usable source"):
        cli.main(["compose", str(tmp_path)])


def test_recompose_without_ffmpeg(tmp_path, monkeypatch):
    summary = {"fps": 30, "switches_raw": [[0.0, "local"]],
               "sources": {"local": {"name": "PC", "file": "PC.mp4", "t0": 0.0, "t_end": 1.0, "frames": 30}}}
    (tmp_path / "session.json").write_text(json.dumps(summary), encoding="utf-8")
    monkeypatch.setattr(cli, "find_ffmpeg", lambda dirs=None: None)
    with pytest.raises(SystemExit, match="ffmpeg not found"):
        cli.main(["compose", str(tmp_path)])


class _FakeProbe:
    def __init__(self, ffmpeg):
        self.ffmpeg = ffmpeg

    def wait(self, timeout=90.0):
        return "libx264", ["-c:v", "libx264"]


@pytest.fixture
def fake_render(monkeypatch):
    monkeypatch.setattr(cli, "find_ffmpeg", lambda dirs=None: "ffmpeg")
    monkeypatch.setattr(cli, "EncoderProbe", _FakeProbe)
    seen = {}

    def render(cut_plan, sources, output, ffmpeg, progress=None, encoder=None, size=None, chroma="420",
               sounds=None):
        seen.update(plan=cut_plan, sources=sources, output=output, encoder=encoder, size=size, chroma=chroma,
                    sounds=sounds)
        progress(1.0, "done")
        return output

    monkeypatch.setattr(cli.compose, "render", render)
    return seen


def test_recompose_uses_saved_switches(tmp_path, fake_render, capsys):
    summary = {"fps": 30, "switches": [{"t": 0.0, "station": "local"}],
               "sources": {"local": {"name": "PC", "file": "PC.mp4", "t0": 0.0, "t_end": 1.0, "frames": 30}}}
    (tmp_path / "session.json").write_text(json.dumps(summary), encoding="utf-8")
    assert cli.main(["compose", str(tmp_path), "--output", "again.mp4"]) == 0
    assert fake_render["output"] == tmp_path / "again.mp4"
    assert fake_render["sources"]["local"]["path"] == str(tmp_path / "PC.mp4")
    assert fake_render["plan"]["frames"] == 30
    assert fake_render["size"] == (1920, 1080)
    assert fake_render["encoder"] == final_encoder("libx264", 1920, 1080)
    assert "(1920x1080)" in capsys.readouterr().out


def test_recompose_new_switches_by_screen_name(tmp_path, fake_render):
    """Switch times count from the first recording's start, screens are named
    like "PC-B#2", and the 4K screen sets the final size."""
    t0 = 1_800_000_000.0
    sources = {
        "local/PC-A_screen1.mp4": {"name": "PC-A", "label": "PC-A", "station_id": "local", "logical": "local#1",
                                   "monitor": 1, "file": "PC-A_screen1.mp4", "t0": t0 + 2, "t_end": t0 + 12,
                                   "frames": 300, "width": 1920, "height": 1080},
        f"{B}/PC-B_screen2.mp4": {"name": "PC-B", "label": "PC-B screen 2", "station_id": B, "logical": f"{B}#2",
                                  "monitor": 2, "file": "PC-B_screen2.mp4", "t0": t0, "t_end": t0 + 10,
                                  "frames": 300, "width": 3840, "height": 2160},
    }
    summary = {"fps": 30, "switches_raw": [[t0, "local#1"]], "sources": sources}
    (tmp_path / "session.json").write_text(json.dumps(summary), encoding="utf-8")
    assert cli.main(["compose", str(tmp_path), "--switches", "0:PC-B#2, 5:PC-A"]) == 0
    cut_plan = fake_render["plan"]
    assert cut_plan["start"] == t0 and cut_plan["frames"] == 360
    assert [(s["logical"], s["first_frame"], s["frames"]) for s in cut_plan["segments"]] == [
        (f"{B}#2", 0, 150), ("local#1", 150, 210)]
    assert fake_render["size"] == (3840, 2160)
    assert fake_render["encoder"] == final_encoder("libx264", 3840, 2160)
    assert fake_render["sources"][f"{B}/PC-B_screen2.mp4"]["path"] == str(tmp_path / "PC-B_screen2.mp4")


@pytest.mark.parametrize(("command", "module", "function"), [
    ("export", "syncscreen.export", "export_all"), ("report", "syncscreen.report", "write_report")])
def test_export_and_report_dispatch(tmp_path, monkeypatch, capsys, command, module, function):
    seen = []

    def fake(folder):
        seen.append(folder)
        return [folder / "a.out", folder / "b.out"]

    monkeypatch.setattr(f"{module}.{function}", fake)
    assert cli.main([command, str(tmp_path)]) == 0
    assert seen == [tmp_path]
    assert capsys.readouterr().out.split() == [str(tmp_path / "a.out"), str(tmp_path / "b.out")]


def test_serve_starts_and_stops(tmp_path, monkeypatch, capsys, x264_only):
    """serve() wires everything together; the HTTP server is replaced by a stub."""
    import werkzeug.serving

    from syncscreen import network, winutil

    monkeypatch.setattr(winutil, "raise_process_priority", lambda: None)
    monkeypatch.setattr(winutil, "disable_console_quick_edit", lambda: None)

    class StubServer:
        def serve_forever(self):
            raise KeyboardInterrupt

    created = {}

    def fake_make_server(host, port, app, threaded):
        created.update(host=host, port=port, app=app, threaded=threaded)
        return StubServer()

    monkeypatch.setattr(werkzeug.serving, "make_server", fake_make_server)
    monkeypatch.setattr(cli, "answer_discovery", lambda card, *a, **k: created.setdefault("card", card()))
    monkeypatch.setattr(network, "answer_discovery", lambda *a, **k: None)
    code = cli.main(["--data-dir", str(tmp_path), "--synthetic", "--no-browser", "--port", "5999",
                     "--name", "PC-CLI", "--host", "127.0.0.1"])
    assert code == 0
    assert created["host"] == "127.0.0.1" and created["port"] == 5999 and created["threaded"] is True
    hint = created["card"].pop("key_hint")
    assert created["card"] == {"name": "PC-CLI", "port": 5999}
    assert len(hint) == 12  # fingerprint of the key, never the key itself
    assert (tmp_path / "key.txt").is_file() and (tmp_path / "recordings").is_dir()
    out = capsys.readouterr().out
    assert "PC-CLI" in out and "5999" in out and "Stopping." in out
