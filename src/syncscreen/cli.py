"""Command line: run a station, or rebuild the final video of a session."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import webbrowser
from pathlib import Path

from syncscreen import __version__, auth, compose, winutil
from syncscreen.capture import LocalStation
from syncscreen.control import ControlRoom
from syncscreen.ffmpeg import EncoderProbe, final_encoder, find_ffmpeg
from syncscreen.host import HostGuard, HostLink
from syncscreen.network import PeerClient, answer_discovery, load_or_create_key, local_ip
from syncscreen.schedule import Scheduler

log = logging.getLogger("syncscreen")


def default_data_dir() -> Path:
    env = os.environ.get("SYNCSCREEN_HOME")
    return Path(env) if env else Path.home() / "SyncScreen"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="syncscreen", description="Synchronized multi-PC screen recording.")
    parser.add_argument("--version", action="version", version=f"SyncScreen {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="run a station (default)")
    serve.add_argument("--port", type=int, default=5000)
    serve.add_argument("--host", default="0.0.0.0", help="listening address (default: all interfaces)")
    serve.add_argument("--name", help="station name shown in videos (default: computer name)")
    serve.add_argument("--data-dir", type=Path, default=None,
                       help="folder for recordings, key and settings (default: ~/SyncScreen)")
    serve.add_argument("--synthetic", action="store_true", help="use a synthetic test screen (no capture)")
    serve.add_argument("--no-browser", action="store_true", help="do not open the web page")
    serve.add_argument("--log-level", default="INFO")

    rebuild = sub.add_parser("compose", help="rebuild the final video of a session, optionally with new switches")
    rebuild.add_argument("session", type=Path, help="session folder containing session.json")
    rebuild.add_argument("--switches",
                         help='e.g. "0:local#1, 95.5:PC-SIM, 120:PC-SIM#2" (seconds from the video start; '
                              'a station name alone means its first screen)')
    rebuild.add_argument("--output", default="final.mp4")

    export = sub.add_parser("export", help="write the edit of a session for video editors (EDL, OTIO, FCPXML)")
    export.add_argument("session", type=Path, help="session folder containing session.json")

    report = sub.add_parser("report", help="write the synchronization report of a session (JSON and HTML)")
    report.add_argument("session", type=Path, help="session folder containing session.json")

    mcp = sub.add_parser("mcp", help="MCP server (stdio) to drive the SyncScreen running on this PC from an AI client")
    mcp.add_argument("--port", type=int, default=5000, help="port of the SyncScreen running on this PC")
    return parser


def serve(args: argparse.Namespace) -> int:
    from werkzeug.serving import make_server

    from syncscreen.web import create_app

    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    winutil.disable_console_quick_edit()
    winutil.raise_process_priority()

    data_dir: Path = (args.data_dir or default_data_dir()).resolve()
    recordings = data_dir / "recordings"
    recordings.mkdir(parents=True, exist_ok=True)
    key = load_or_create_key(data_dir / "key.txt")
    ffmpeg = find_ffmpeg([data_dir / "bin"])

    station = LocalStation(recordings, ffmpeg, name=args.name, port=args.port, synthetic=args.synthetic)
    room = ControlRoom(station, recordings, PeerClient(key), ffmpeg, peers_file=data_dir / "peers.json")
    hint = auth.key_hint(key)
    answer_discovery(lambda: {"name": station.name, "port": args.port, "key_hint": hint})
    link = HostLink(data_dir / "host.json")
    scheduler = Scheduler(HostGuard(room, link), data_dir / "schedule.json")
    scheduler.start()
    app = create_app(station, room, key, recordings, link=link, scheduler=scheduler)

    ip = local_ip()
    url = f"http://127.0.0.1:{args.port}"
    print("=" * 64)
    print(f" SyncScreen {__version__}: {station.name}")
    print(f" On this PC        : {url}")
    print(f" From another PC   : add the address {ip}:{args.port}")
    print(f" Data folder       : {data_dir}")
    print(f" Shared key        : {data_dir / 'key.txt'} (copy it to every station)")
    print(f" ffmpeg            : {ffmpeg or 'NOT FOUND'}")
    print("=" * 64, flush=True)

    server = make_server(args.host, args.port, app, threaded=True)
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping.")
    finally:
        scheduler.close()
        room.close()
        if station.recording():
            station.stop()
    return 0


def source_names(sources: dict) -> dict[str, str]:
    """Every way to name a screen on the command line, mapped to its id."""
    names: dict[str, str] = {}
    for rid, src in sorted(sources.items(), key=lambda item: (item[1].get("monitor") or 0, item[0])):
        logical = src.get("logical") or rid
        station = src.get("station_id") or rid
        for key in (logical, src.get("label"), f"{src.get('name')}#{src.get('monitor')}", station,
                    src.get("name")):
            if key and str(key) not in names:
                names[str(key)] = logical
    return names


def parse_switches(text: str, video_start: float, sources: dict) -> list[list]:
    names = source_names(sources)
    switches = []
    for part in text.split(","):
        seconds, who = part.strip().split(":", 1)
        who = who.strip()
        if who not in names:
            raise SystemExit(f"Unknown screen: {who} (known: {', '.join(sorted(names))})")
        switches.append([video_start + float(seconds), names[who]])
    return switches


def recompose(args: argparse.Namespace) -> int:
    folder: Path = args.session
    summary = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    sources = summary.get("sources") or {}
    if not sources:
        raise SystemExit("This session has no usable source video")
    for src in sources.values():
        src["path"] = str(folder / src["file"])
    if args.switches:
        video_start = min(src["t0"] for src in sources.values())
        switches = parse_switches(args.switches, video_start, sources)
    else:
        switches = summary.get("switches_raw") or [[s["t"], s["station"]] for s in summary.get("switches", [])]
    ffmpeg = find_ffmpeg([default_data_dir() / "bin"])
    if not ffmpeg:
        raise SystemExit("ffmpeg not found")
    cut_plan = compose.plan(sources, switches, summary["fps"], stop=summary.get("stopped"))

    def show(fraction: float, message: str) -> None:
        print(f"\r{message} ({fraction:.0%})   ", end="", flush=True)

    size = compose.output_size(sources)
    chroma = compose.chroma_of(sources)
    encoder_name, _ = EncoderProbe(ffmpeg).wait()
    sounds = [dict(x, path=str(folder / x["file"])) for x in (summary.get("sounds") or {}).values()]
    output = compose.render(cut_plan, sources, folder / args.output, ffmpeg, show,
                            encoder=final_encoder(encoder_name, *size, chroma=chroma), size=size, chroma=chroma,
                            sounds=sounds)
    print(f"\n{output} ({size[0]}x{size[1]})")
    return 0


def export_session(args: argparse.Namespace) -> int:
    from syncscreen import export

    for path in export.export_all(args.session):
        print(path)
    return 0


def report_session(args: argparse.Namespace) -> int:
    from syncscreen import report

    for path in report.write_report(args.session):
        print(path)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version"):
        argv = ["serve", *argv]
    args = parser.parse_args(argv)
    if args.command == "compose":
        return recompose(args)
    if args.command == "export":
        return export_session(args)
    if args.command == "report":
        return report_session(args)
    if args.command == "mcp":
        from syncscreen.ai.mcp_server import run_mcp

        try:
            return run_mcp(args.port)
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from None
    return serve(args)
