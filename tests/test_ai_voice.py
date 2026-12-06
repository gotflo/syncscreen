"""Local voice commands: settings, fallback without faster-whisper, and
transcription with a fake Whisper model (no weights are downloaded)."""
from __future__ import annotations

import builtins
from types import SimpleNamespace

import pytest

from syncscreen.ai import voice


class FakeWhisper:
    def __init__(self, texts=("  Montre le PC 2 ", "et pose un marqueur. "), error=None):
        self.texts = texts
        self.error = error
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append((audio.read(), kwargs))
        if self.error:
            raise self.error
        return (SimpleNamespace(text=t) for t in self.texts), SimpleNamespace(language="fr")


def test_settings_defaults_and_overrides():
    assert voice.settings({}) == {"model": "small", "device": "cpu", "compute_type": "int8", "language": None}
    gpu = voice.settings({"SYNCSCREEN_WHISPER_MODEL": "turbo", "SYNCSCREEN_WHISPER_DEVICE": "cuda",
                          "SYNCSCREEN_WHISPER_LANGUAGE": "fr"})
    assert gpu == {"model": "turbo", "device": "cuda", "compute_type": "int8_float16", "language": "fr"}


def test_transcribe_joins_segments_and_passes_options():
    model = FakeWhisper()
    text = voice.transcribe(b"RIFF-audio", "fr-FR", model=model, env={})
    assert text == "Montre le PC 2 et pose un marqueur."
    audio, options = model.calls[0]
    assert audio == b"RIFF-audio"
    assert options["language"] == "fr" and options["vad_filter"] is True
    assert "SyncScreen" in options["initial_prompt"]


def test_transcribe_checks_the_audio():
    with pytest.raises(ValueError, match="Empty"):
        voice.transcribe(b"", model=FakeWhisper())
    with pytest.raises(ValueError, match="too long"):
        voice.transcribe(b"x" * (voice.MAX_AUDIO_BYTES + 1), model=FakeWhisper())
    with pytest.raises(ValueError, match="could not be transcribed"):
        voice.transcribe(b"junk", model=FakeWhisper(error=OSError("bad data")))


def test_missing_dependency_is_reported(monkeypatch):
    real_import = builtins.__import__

    def no_whisper(name, *args, **kwargs):
        if name == "faster_whisper":
            raise ImportError("No module named 'faster_whisper'")
        return real_import(name, *args, **kwargs)

    voice.unload()
    monkeypatch.setattr(builtins, "__import__", no_whisper)
    with pytest.raises(voice.VoiceUnavailable, match=r"syncscreen\[voice\]"):
        voice.transcribe(b"audio", env={})


def test_model_is_loaded_once(monkeypatch):
    created = []

    class FakeModule:
        class WhisperModel(FakeWhisper):
            def __init__(self, name, device, compute_type):
                super().__init__()
                created.append((name, device, compute_type))

    voice.unload()
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", FakeModule)
    env = {"SYNCSCREEN_WHISPER_MODEL": "base"}
    assert voice.transcribe(b"a", env=env) == "Montre le PC 2 et pose un marqueur."
    voice.transcribe(b"b", env=env)
    assert created == [("base", "cpu", "int8")]
    assert voice.status(env)["loaded"] is True and voice.status(env)["local"] is True
    voice.unload()
    assert voice.status(env)["loaded"] is False
