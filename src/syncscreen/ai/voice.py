"""Local speech-to-text for voice commands, with faster-whisper.

Optional: ``pip install "syncscreen[voice]"``. Everything runs on this PC; no
audio leaves it. The Whisper weights are downloaded from Hugging Face the
first time a model is used (about 460 MB for ``small``), then read from the
local cache.

Settings (environment variables):

* ``SYNCSCREEN_WHISPER_MODEL``: ``small`` (default), ``base``, ``medium``,
  ``turbo`` (large-v3-turbo, best with a GPU), or a local folder.
* ``SYNCSCREEN_WHISPER_DEVICE``: ``cpu`` (default, leaves the GPU to the
  language model), ``cuda`` or ``auto``. CUDA needs CUDA 12 and cuDNN 9.
* ``SYNCSCREEN_WHISPER_COMPUTE``: ``int8`` (default on CPU), ``int8_float16``
  (default on GPU), ``float16``...
* ``SYNCSCREEN_WHISPER_LANGUAGE``: ``fr``, ``en``... (default: detected).

``transcribe(audio)`` accepts any format that PyAV decodes: WAV, WebM/Opus
from a browser ``MediaRecorder``, Ogg, MP3.
"""
from __future__ import annotations

import importlib.util
import io
import logging
import os
import sys
import threading
from collections.abc import Mapping
from typing import Any

from syncscreen.ai.providers import AssistantUnavailable

log = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 12 * 1024 * 1024
# Words the recognizer should expect: names of actions and of the tool.
PROMPT = ("SyncScreen. Démarre l'enregistrement, montre le PC 2, écran 1, pose un marqueur, arrête. "
          "Start recording, show PC 2, screen 1, add a marker, stop.")

_lock = threading.Lock()
_model: Any = None
_model_key: tuple[str, str, str] | None = None


class VoiceUnavailable(AssistantUnavailable):
    """faster-whisper is not installed or the model cannot be loaded."""


def settings(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    env = os.environ if env is None else env
    device = (env.get("SYNCSCREEN_WHISPER_DEVICE") or "cpu").strip().lower()
    compute = (env.get("SYNCSCREEN_WHISPER_COMPUTE") or "").strip().lower()
    if not compute:
        compute = "int8" if device == "cpu" else ("int8_float16" if device == "cuda" else "default")
    return {"model": (env.get("SYNCSCREEN_WHISPER_MODEL") or "small").strip(), "device": device,
            "compute_type": compute, "language": (env.get("SYNCSCREEN_WHISPER_LANGUAGE") or "").strip() or None}


def available() -> bool:
    if sys.modules.get("faster_whisper") is not None:
        return True
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


def status(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    config = settings(env)
    return {"available": available(), "engine": "faster-whisper", "model": config["model"],
            "device": config["device"], "loaded": _model is not None and _model_key == _key(config),
            "local": True}


def _key(config: Mapping[str, Any]) -> tuple[str, str, str]:
    return (config["model"], config["device"], config["compute_type"])


def load_model(env: Mapping[str, str] | None = None) -> Any:
    """The Whisper model, loaded once and kept (loading takes a few seconds)."""
    global _model, _model_key
    config = settings(env)
    with _lock:
        if _model is not None and _model_key == _key(config):
            return _model
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise VoiceUnavailable(
                'Voice commands need the optional dependency: pip install "syncscreen[voice]"') from exc
        try:
            _model = WhisperModel(config["model"], device=config["device"], compute_type=config["compute_type"])
        except Exception as exc:  # noqa: BLE001 - download, CUDA or file errors: shown to the user
            raise VoiceUnavailable(f"The Whisper model '{config['model']}' could not be loaded "
                                   f"on {config['device']}: {exc}") from exc
        _model_key = _key(config)
        log.info("Whisper model %s loaded on %s (%s)", *_model_key)
        return _model


def unload() -> None:
    """Free the memory used by the model."""
    global _model, _model_key
    with _lock:
        _model, _model_key = None, None


def transcribe(audio: bytes, language: str | None = None, *, model: Any = None,
               env: Mapping[str, str] | None = None) -> str:
    """Text spoken in ``audio`` (WAV, WebM, Ogg...), or an empty string if nobody spoke."""
    if not audio:
        raise ValueError("Empty audio")
    if len(audio) > MAX_AUDIO_BYTES:
        raise ValueError("Audio too long for a voice command")
    whisper = model if model is not None else load_model(env)
    language = (language or settings(env)["language"] or None)
    if language:
        language = language.split("-")[0].lower()
    try:
        segments, _info = whisper.transcribe(
            io.BytesIO(audio), language=language, beam_size=5, condition_on_previous_text=False,
            initial_prompt=PROMPT, vad_filter=True, vad_parameters={"min_silence_duration_ms": 500})
        text = " ".join(segment.text.strip() for segment in segments)
    except Exception as exc:  # noqa: BLE001 - unreadable audio, for example
        raise ValueError(f"The audio could not be transcribed ({type(exc).__name__})") from exc
    return " ".join(text.split())
