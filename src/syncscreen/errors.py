"""Codes for the errors and notices shown on the page.

The server writes its messages in English; the page shows them in the
user's language. Each known message gets a stable code and its parameters
(a PC name, a screen), which the page translates. An unknown message keeps
its English text.
"""
from __future__ import annotations

import re
from typing import Any

# (code, pattern). The first pattern that matches gives the code; named
# groups become the parameters. Messages from another PC arrive prefixed with
# its name ("PC-B: ..."), which the patterns accept.
_PREFIX = r"(?:(?P<name>[^:;]{1,64}?): )?"
PATTERNS: list[tuple[str, re.Pattern[str]]] = [(code, re.compile(pattern, re.IGNORECASE)) for code, pattern in [
    ("last_screen", r"At least one screen must stay recorded"),
    ("screen_not_recorded", r"(?P<label>.+?) is not being recorded"),
    ("unknown_screen", r"Unknown (?:screen|monitor)\S* (?P<monitor>\S+?)(?: on (?P<name>.+?))?(?=\. |\.?$)"),
    ("host_unreachable", r"The host (?P<name>.+?) is unreachable"),
    ("managed_by_host", r"(?:This PC|(?P<name>.+?)) is managed by the host (?P<host>[^:]+?)(?::|$)"),
    ("is_host", r"(?P<name>.+?) is the host: recordings are started from its page"),
    ("key_refused", _PREFIX + r"key refused"),
    ("no_recording_here", _PREFIX + r"No recording of this session on this station"),
    ("session_running", r"A session is already running"),
    ("host_released", r"(?P<name>.+?) released the host (?P<host>.+?): designate it again"),
    ("no_session", r"No recording in progress|Markers can only be added while recording"),
    ("wait_final", r"Wait until the final video is ready"),
    ("ffmpeg_missing", _PREFIX + r"ffmpeg not found"),
    ("version_mismatch", r"(?P<name>.+?) runs SyncScreen (?P<version>\S+?),"),
    ("busy", r"Already recording on (?P<names>.+?): stop it first"),
    ("no_screen", r"Choose at least one screen to record"),
    ("unreachable", _PREFIX + r"unreachable"),
]]


def classify(message: str) -> tuple[str | None, dict[str, Any]]:
    """Code and parameters of a message, or (None, {}) when it is not known."""
    text = str(message or "").strip()
    for code, pattern in PATTERNS:
        match = pattern.match(text)
        if match:
            return code, {k: v.strip() for k, v in match.groupdict().items() if v}
    return None, {}


def body(message: str, **extra: Any) -> dict[str, Any]:
    """JSON body of an error response: English text, code and parameters."""
    code, params = classify(message)
    return {"error": message, "code": code, "params": params, **extra}


NOTICE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [(code, re.compile(pattern, re.IGNORECASE)) for code, pattern in [
    ("screen_gone", r"A screen of (?P<name>.+?) is gone"),
    ("mic_missing", r"Microphone not recorded on (?P<name>.+?): no device found"),
    ("screen_sound_missing", r"Screen sound not recorded on (?P<name>.+?): no device found"),
    ("low_disk", r"Low disk space on (?P<name>.+?): (?P<gb>[\d.]+) GB left"),
    ("sync_test", r"Synchronization test: (?P<count>\d+) flashes sent"),
    ("stop_failed", r"Could not stop (?P<names>.+?): it may still be recording"),
    ("stopped_without_assembly", r"Recordings stopped on (?P<names>.+?), without assembly"),
    ("host_released_locally", r"The host was released on this PC only"),
    ("host_not_known", r"Host set, but not yet known by (?P<names>.+?): they will be told"),
    ("host_some_missing", r"Host set; some stations were not added"),
    ("station_lost", r"(?P<name>.+?) stopped answering during the recording"),
    ("station_restarted", r"(?P<name>.+?) lost its recording: it joins again"),
    ("station_back", r"(?P<name>.+?) is back in the recording"),
    ("rejoin_failed", r"(?P<name>.+?) could not join the recording again"),
    ("session_recovered", r"Interrupted session (?P<session>\S+) assembled"),
    ("host_back", r"The former host (?P<name>.+?) is back"),
]]


def classify_notice(text: str) -> tuple[str | None, dict[str, Any]]:
    """Code and parameters of a notice of the control room."""
    for code, pattern in NOTICE_PATTERNS:
        match = pattern.match(str(text or "").strip())
        if match:
            return code, {k: v.strip() for k, v in match.groupdict().items() if v}
    return None, {}
