# Architecture

This page is for developers and for people who want to drive SyncScreen from
another program.

## Pieces

Every PC runs the same program, `syncscreen serve`. It holds three roles:

| Role | Module | Does |
|---|---|---|
| Station | `capture.py` | Captures the screens of this PC, encodes one file per screen, answers the clock requests. |
| Control room | `control.py` | Plans a session over several stations, switches, markers, final assembly. |
| Web page | `web.py`, `templates/`, `static/` | The page, the REST API and the real-time events. |

Around them:

| Module | Does |
|---|---|
| `host.py` | Host PC: the link to the host, the shared room seen by members, the guard that keeps members from starting on their own. |
| `clock.py` | Clock offset and drift between PCs (NTP-like exchanges, robust line fit). |
| `compose.py` | Plan and render of the final video from the full recordings and the switches; sound mix. |
| `audio.py` | Sound of the screen and microphone: capture timed by the station clock, FLAC files. |
| `ffmpeg.py` | Encoder probing (NVENC, Quick Sync, AMF, x264) and encoding settings by resolution. |
| `validate.py` | Flash test: finds the flashes in the videos and measures the remaining error. |
| `report.py`, `export.py` | Synchronization report; EDL, OTIO and FCPXML exports. |
| `director.py` | Automatic director: activity per screen, suggestion or switch. |
| `schedule.py` | Scheduled recordings. |
| `lsl.py` | Lab Streaming Layer output. |
| `auth.py`, `network.py` | Signed requests between PCs, discovery. |
| `assistant.py`, `ai/` | Assistant, AI providers, tools, MCP server, LangChain tools, voice. |

## Names

- A **station** is a PC running SyncScreen. Its id is `local` for this PC and
  `ip:port` for the others.
- A **source** is one screen of one station: `station#monitor`, for example
  `local#1` or `192.168.1.20:5000#2`.
- A **recording** is one file of one source: `station/file`. A screen that
  leaves a session and joins it again gives two recordings.

## A session

1. The control room checks every station, measures the clocks and sends
   `start` with the chosen screens.
2. Each station records each screen to its own file, with a timestamp per
   frame. Ticking a screen during the session sends `add`; unticking it sends
   `remove`. It also records the sound chosen for it (`screen`, `mic`), one
   FLAC file per source.
3. Switches and markers are stored with the control room's clock.
4. At the stop, the control room collects the files, converts every
   timestamp to its own clock (offset and drift per station), then renders the
   final video. It writes `session.json`, the report and the exports.

The final video follows the switches. When the screen on air has no image at
some moment (it left, or it had not joined yet), the previous screen is held.

The sound does not follow the switches: every sound file is mixed over the
whole video, at its place in time. A block of sound is read a little after it
was captured; the smallest delay over one second dates the first sample. A
sudden jump of that delay (more than 50 ms) is sound lost or doubled: silence
is added, or sound removed, so what follows stays in place. The sound card's
clock and the PCs' clocks run a little fast or slow: at the assembly, one
sample is doubled or removed at regular intervals, so the sound fits its span
on the control room's clock. Synthetic beeps land within 0.1 ms in the final
video (measured). The sound of a PC is placed with the same clock offset as
its images: they stay together, even when that offset is measured a few
milliseconds off. FLAC adds no delay at the start, unlike AAC (21 ms).

## Host

`host.json` holds the address of the host, or `self` on the host itself.
Members subscribe to the host's events and send it every order. The host
re-sends its address every 10 seconds to members that forgot it. A member
refuses recording orders that do not come from its host.

## API

All requests that change something are `POST` with a JSON body. Requests from
another PC are signed (see [SECURITY.md](../../SECURITY.md)); requests from
the PC itself are trusted.

Real time: `GET /api/events` is a Server-Sent Events stream. Each event holds
the full state (`GET /api/control` gives the same state once).

| Route | Body | Does |
|---|---|---|
| `POST /api/control/start` | `{"shown": "local#1"}` (optional) | Start with the ticked screens. |
| `POST /api/control/stop` | | Stop and assemble. |
| `POST /api/control/switch` | `{"source": "local#2"}` | Show a screen. |
| `POST /api/control/marker` | `{"label": "..."}` | Add a marker. |
| `POST /api/control/stations` | `{"address": "192.168.1.20"}` | Add a PC. |
| `POST /api/control/stations/<id>/monitors` | `{"monitors": [1, 2]}` | Tick screens (also during a session). |
| `POST /api/control/stations/<id>/sound` | `{"sound": ["screen", "mic"]}` | Sound recorded on a PC: `screen`, `mic`, both or none (before recording). |
| `GET /api/control/stations/<id>/preview?monitor=2` | | JPEG of a screen. |
| `GET /api/control/program` | | Live program (MJPEG). |
| `POST /api/control/quality` | `{"quality": "native"}` | `native` (up to 4K), `max` (up to 4K, full color 4:4:4) or `1080p`. |
| `POST /api/control/cursor` | `{"cursor": false}` | Mouse pointer in the recordings: `true` (default) or `false`. |
| `POST /api/control/director` | `{"mode": "suggest"}` | `off`, `suggest` or `auto`. |
| `GET /api/schedule`, `POST /api/schedule` | see [scheduling](scheduling.md) | Scheduled recordings. |
| `GET /api/host`, `POST /api/host/designate` | `{"station": "<id>"}` | Host PC. |
| `GET /api/sessions` | | Recordings of this PC, with report, exports and interrupted sessions. |
| `POST /api/sessions/<name>/recover` | | Assemble a session whose control room stopped while recording. |
| `GET /api/assistant/status` | | Model in use, local or online, voice. |
| `POST /api/assistant` | `{"message": "...", "language": "fr"}` | Ask the assistant. |
| `POST /api/assistant/confirm` | `{"answer": true}` | Answer its confirmation question. |
| `GET /api/assistant/tools`, `POST /api/assistant/tool` | `{"name", "arguments"}` | The tools, for agents on this PC (MCP, LangChain). |

Station routes (`/api/recording/*`, `/api/clock`, `/api/proof`, `/api/info`)
are used between PCs and are not meant to be called by hand.

Errors are JSON: `{"error": "English text", "code": "last_screen", "params": {}}`.
The page translates the code; `src/syncscreen/errors.py` lists them. The
state's `notice` follows the same idea: `{"id", "code", "text", "params"}`.

## When a PC fails

- A PC that stops answering during a recording is marked as lost; if it was
  on air, another recorded screen is shown. When it answers again without its
  recording (it restarted), its recording is closed with what was last seen
  and it joins again on its own, in a new file.
- The final video never reads a recording outside its own time: a gap keeps
  the last image shown.
- If the control room itself stops while recording, its journal
  (`session_journal.json`) stays in the session folder. After a restart, the
  session is listed as interrupted and can be assembled: the stations are
  stopped and the files collected as usual.
- A PC recorded by a control room that has gone silent for 10 seconds can
  stop its recording from its own page.

## Files of a session

```
session_YYYYMMDD_HHMMSS/
  PC-A_screen1.mp4        full recording of a screen
  PC-A_screen1.json       timestamp of every frame
  PC-A_screen_sound.flac  sound of the screen (what the PC plays)
  PC-A_microphone.flac    microphone
  PC-A_microphone.json    time of the first and last sample, samples
  final.mp4               assembled video
  session.json            plan, clocks, switches, markers
  sync_report.html/json   synchronization report
  session.edl/otio/fcpxml edit for video editors
```
