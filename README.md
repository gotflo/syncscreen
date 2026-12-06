# SyncScreen

[![CI](https://github.com/gotflo/syncscreen/actions/workflows/ci.yml/badge.svg)](https://github.com/gotflo/syncscreen/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)

Synchronized screen recording on one or several PCs, with live switching,
non-destructive editing and a frame-accurate final video.

[Version française](README.fr.md)

SyncScreen records the screens you choose, on this PC and on other PCs of the
same network, at their native resolution (up to 4K), with their sound. During
the recording you pick which screen appears in the video, like a director in
a control room. At the end, SyncScreen assembles one final video, corrected
for the clock differences between the PCs. Every full recording is kept, so
the edit can be done again later.

It is made for laboratories, simulators and classrooms: user studies,
training sessions, tutorials recorded on several machines at once.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Quick start](#quick-start)
- [Recording options](#recording-options)
- [Command line](#command-line)
- [How the synchronization works](#how-the-synchronization-works)
- [Assistant](#assistant)
- [Security](#security)
- [Development](#development)
- [Documentation](#documentation)
- [Citation and license](#citation-and-license)

## Features

**Recording**

- **Screens of your choice.** Your main screen, several screens of one PC, or
  screens of several PCs. Tick or untick a screen at any time, even during a
  recording: it joins or leaves the video at once.
- **Sharp images.** Native resolution up to 3840x2160, hardware encoding when
  available (NVIDIA NVENC, Intel Quick Sync, AMD AMF), final video from Full
  HD to 4K. The **Max** quality keeps the color of every pixel (4:4:4).
- **Sound.** Each PC can record the sound of its screen (what it plays) and
  its microphone (the voices and the room around it).
- **Mouse pointer.** Drawn with its real shape, at its place, on the screen
  that holds it.
- **Scheduled recordings.** Once, every day or on chosen days of the week.

**Several PCs**

- **Same application on every PC.** Any PC can drive the recording, or one PC
  can be designated host and manage the others.
- **Synchronization you can check.** The clock offset and drift of every PC
  are measured during the session and corrected per recording. A flash test
  measures the remaining error in the videos, and each session gets a
  synchronization report (HTML and JSON).
- **Robust to failures.** A PC lost during a recording is detected, another
  screen goes on air, and the PC joins again by itself when it answers. A
  session interrupted by a crash can still be assembled.

**Live control**

- **Real time.** Every open page shows the same state at once: recording,
  screens, switches, markers. A live program output shows the screen on air.
- **Automatic director** (optional). It suggests, or makes, a switch when the
  activity moves to another screen.
- **Assistant** (optional). Drive the recording in plain English or French,
  by text or voice, with a model that runs on your own PC.

**After the session**

- **Non-destructive editing.** `syncscreen compose` rebuilds the video with
  other switches. Exports for video editors: EDL, OpenTimelineIO, FCPXML.
- **Lab Streaming Layer.** Frame timestamps of every recording and event
  markers, to align the videos with EEG, eye tracking or other signals.

## Requirements

- Windows 10 or 11. SyncScreen is developed and tested on Windows. Linux and
  macOS are supported by the code but less tested: the mouse pointer is drawn
  on Windows only, and macOS records only the microphone.
- Python 3.10 or later.
- ffmpeg. If it is not installed, the `ffmpeg` extra brings one.
- Optional: an NVIDIA, Intel or AMD graphics chip for hardware encoding. 4K at
  30 images per second needs it.

## Install

```
git clone https://github.com/gotflo/syncscreen.git
cd syncscreen
```

On Windows, the simplest way is the launcher: double-click
`scripts/windows/start.cmd`. The first time, it creates a Python environment
and installs SyncScreen in it. Then it opens the page.

With pip, on any system:

```
python -m venv .venv
.venv\Scripts\activate             (Windows)
source .venv/bin/activate          (Linux, macOS)
pip install -e ".[ffmpeg,lsl]"
syncscreen
```

The page opens at `http://localhost:5000`. Recordings go to `~/SyncScreen`
(change it with `--data-dir` or the `SYNCSCREEN_HOME` variable).

Optional extras:

| Extra | Adds |
|---|---|
| `ffmpeg` | an ffmpeg executable, if none is installed |
| `lsl` | Lab Streaming Layer output |
| `voice` | voice commands, transcribed on this PC (faster-whisper) |
| `mcp` | an MCP server, to drive SyncScreen from an MCP client |
| `langchain` | SyncScreen tools for LangChain |
| `ai` | the online assistant provider (Anthropic) |

The package holds no model weights. The assistant's model is downloaded only
if you ask for it (see [Assistant](#assistant)).

## Quick start

1. Start SyncScreen. Your main screen is ticked under **PCs and screens**.
2. Tick other screens if you want them. Their thumbnails show what they hold.
3. Press **Start**. Click a screen, or press its number, to show it in the
   video. The screen framed in red is the one on air.
4. Press **Stop**. The final video appears under **Recordings on this PC**,
   with the synchronization report and the exports.

### Several PCs

1. Install and start SyncScreen on every PC.
2. Copy `key.txt` from the data folder of the first PC to the data folder of
   the others. The PCs prove to each other that they hold this key; the key
   itself never travels on the network.
3. On the first PC, open **Add another PC** and enter the address of the
   other one, or search the network.
4. Tick the screens to record on each PC.

### Host PC (optional)

Without a host, any PC can drive the recording. With a host, one PC is in
charge: the other PCs show its state, send their orders to it and only accept
recording orders from it. Designate the host from the card of a PC
(**Make host**). Release it from the banner at the top of the page.

## Recording options

**Quality**, chosen before recording:

| Quality | Use |
|---|---|
| Native (default) | Every pixel of the screen, up to 4K. |
| Max 4:4:4 | Native, and the color of every pixel is kept: colored text, thin lines and instruments stay sharp. Files are 6 to 22% larger. They play in VLC or mpv, not in the Windows player. |
| 1080p | For a PC short of power or disk space. |

**Sound**, chosen in the card of each PC: the sound of the screen, the
microphone, both or none. Each sound is kept in its own lossless FLAC file,
timed by the clock of its PC. The final video mixes them on the same timeline
as the images: test beeps land within 0.1 ms. A PC without a microphone or a
sound output still records its screens, and the page says which sound is
missing.

**Mouse pointer**: shown by default, it can be hidden. It is drawn with its
real shape (arrow, hand, text cursor), only on the screen that holds it.

## Command line

```
syncscreen serve [--port 5000] [--name PC-1] [--data-dir DIR] [--synthetic]
syncscreen compose SESSION [--switches "0:local#1, 95.5:PC-SIM#2"]
syncscreen export SESSION
syncscreen report SESSION
syncscreen mcp [--port 5000]
```

`syncscreen` alone runs `serve`. `--synthetic` replaces the capture with a
test pattern and a test tone: useful to try several stations on one PC.

## How the synchronization works

Each PC records each of its screens to its own file, with the time of every
frame on its own clock. During the session, the control room measures the
offset and the drift of each PC's clock, several times, with short exchanges
like NTP. At the stop, it collects the files, converts every time to its own
clock and builds the final video frame by frame, following the switches. The
sound is placed the same way, with the same clock offset as the images of its
PC.

The flash test checks the result end to end: every screen turns white at the
same instant, and SyncScreen measures in the videos how far apart the flashes
are. Details are in [docs/en/architecture.md](docs/en/architecture.md).

## Assistant

The assistant turns a sentence into actions: start, stop, switch, add a
marker, tick a screen, schedule a recording, look at a screen. It only calls
the same functions as the buttons of the page, and it asks before stopping a
recording or removing a PC.

It runs **on your own PC by default**, through [Ollama](https://ollama.com),
or on an OpenAI-compatible server of your network. Nothing leaves your
network. An online provider can be chosen on purpose instead; your messages,
the session state and, when the assistant looks at a screen, a screen image
are then sent to it. The page says which provider is in use.

Setup: open the **Assistant** panel and click **Install the local AI**.
SyncScreen installs Ollama if it is missing (Windows, through winget),
downloads the model suited to the graphics card, then loads it once. Ollama
keeps the model in its own folder, never in SyncScreen's. Simple commands
(start, stop, show PC 2, add a marker, remove screen 2 of PC 2) work without
any model.

| Graphics card | Model | Download |
|---|---|---|
| NVIDIA, 10 GB or more | `qwen3.5:9b` | 6.6 GB |
| NVIDIA, 5 to 10 GB | `qwen3.5:4b` | 3.4 GB |
| smaller, or none | `qwen3.5:2b`, on the processor | 2.7 GB |

On an RTX 4060 with 8 GB, `qwen3.5:4b` passed 24 of 24 test commands during
a two-screen recording, in about 2 s per answer. Without the button: install
Ollama, then run `ollama pull qwen3.5:4b`.

The same tools are available to other programs through an MCP server
(`syncscreen mcp`) and LangChain. See [docs/en/agentic-ai.md](docs/en/agentic-ai.md).

## Security

SyncScreen is meant for a trusted local network. Requests between PCs are
signed with a shared key, the pages only answer private addresses, and they
use a strict content security policy. See [SECURITY.md](SECURITY.md).

## Development

```
pip install -e ".[dev,ffmpeg]"
ruff check src tests
python -m pytest -q
bandit -q -r src -c pyproject.toml
```

The tests need no real screen, no network outside the PC itself and no paid
service. Two stations with synthetic screens can run on one PC: see
[CONTRIBUTING.md](CONTRIBUTING.md).

## Documentation

- [Architecture and API](docs/en/architecture.md)
- [Scheduling recordings](docs/en/scheduling.md)
- [Assistant: models, benchmark and settings](docs/en/agentic-ai.md)
- [Contributing](CONTRIBUTING.md), [Changelog](CHANGELOG.md),
  [Security](SECURITY.md)

## Citation and license

MIT. See [LICENSE](LICENSE). If you use SyncScreen in research, please cite
it: [CITATION.cff](CITATION.cff) gives the reference, and GitHub shows it
under **Cite this repository**.
