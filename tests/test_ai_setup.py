"""Local AI installed on demand (syncscreen.ai.setup): no network, no real Ollama."""
from __future__ import annotations

import json
import time

import pytest

from syncscreen.ai import setup as ai_setup
from syncscreen.ai.providers import ProviderUnavailable


def test_recommend_by_graphics_memory():
    assert ai_setup.recommend({"name": "RTX 4090", "memory_gb": 24.0})["model"] == "qwen3.5:9b"
    eight = ai_setup.recommend({"name": "RTX 4060 Laptop GPU", "memory_gb": 8.0})
    assert eight == {"model": "qwen3.5:4b", "size_gb": 3.4, "runs_on": "graphics card"}
    assert ai_setup.recommend({"name": "MX 450", "memory_gb": 2.0})["runs_on"] == "processor"
    assert ai_setup.recommend(None) == {"model": "qwen3.5:2b", "size_gb": 2.7, "runs_on": "processor"}


class FakeOllama:
    """Answers like Ollama's HTTP API, from memory."""

    def __init__(self, running=True, models=()):
        self.running = running
        self.models = list(models)
        self.loaded = []

    def http_json(self, method, url, payload=None, timeout=None):
        if not self.running:
            raise ProviderUnavailable("127.0.0.1:11434 is unreachable (timed out)")  # what http_json raises
        if url.endswith("/api/version"):
            return {"version": "0.40.21"}
        if url.endswith("/api/tags"):
            return {"models": [{"name": m} for m in self.models]}
        if url.endswith("/api/generate") and method == "POST":
            self.loaded.append(payload["model"])
            return {"done": True}
        raise AssertionError(url)


@pytest.fixture
def fake(monkeypatch):
    ollama = FakeOllama()
    monkeypatch.setattr(ai_setup, "http_json", ollama.http_json)
    monkeypatch.setattr(ai_setup, "gpu", lambda: {"name": "RTX 4060 Laptop GPU", "memory_gb": 8.0})
    return ollama


def wait_job(setup, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and setup.status()["job"]["state"] == "running":
        time.sleep(0.02)
    return setup.status()["job"]


def test_status_without_ollama(fake, monkeypatch):
    fake.running = False
    monkeypatch.setattr(ai_setup, "ollama_program", lambda: None)
    state = ai_setup.Setup(env={}).status()
    assert state["ollama"] == {"installed": False, "running": False, "version": None,
                               "url": "http://127.0.0.1:11434", "download": "https://ollama.com/download"}
    assert state["models"] == [] and state["recommended"]["model"] == "qwen3.5:4b"
    assert state["job"]["state"] == "idle"


def test_install_downloads_the_model_then_tells_the_assistant(fake, monkeypatch):
    ready = []
    pulled = []

    def pull(self, model):
        self._set(done=5, total=10)
        pulled.append(model)
        fake.models.append(model)

    monkeypatch.setattr(ai_setup.Setup, "_pull", pull)
    setup = ai_setup.Setup(env={}, on_ready=lambda: ready.append(True))
    assert setup.install()["job"]["state"] in ("running", "done")
    job = wait_job(setup)
    assert job["state"] == "done" and job["model"] == "qwen3.5:4b" and job["error"] is None
    assert pulled == ["qwen3.5:4b"] and ready == [True]
    assert fake.loaded == ["qwen3.5:4b"]  # loaded once, so the first question is answered at once
    assert setup.status()["models"] == ["qwen3.5:4b"]
    # Already there: nothing is downloaded again.
    setup.install("qwen3.5:4b")
    assert wait_job(setup)["state"] == "done" and pulled == ["qwen3.5:4b"]


def test_install_refuses_unknown_models_and_reports_failures(fake, monkeypatch):
    setup = ai_setup.Setup(env={})
    with pytest.raises(ValueError, match="Unknown model"):
        setup.install("some-huge-model:70b")

    def fail(self, model):
        raise RuntimeError("no space left on device")

    monkeypatch.setattr(ai_setup.Setup, "_pull", fail)
    setup.install("qwen3.5:2b")
    job = wait_job(setup)
    assert job["state"] == "failed" and "no space left" in job["error"]


def test_without_winget_the_user_is_sent_to_the_download_page(fake, monkeypatch):
    fake.running = False
    monkeypatch.setattr(ai_setup, "ollama_program", lambda: None)
    monkeypatch.setattr(ai_setup.shutil, "which", lambda name: None)
    setup = ai_setup.Setup(env={})
    setup.install("qwen3.5:2b")
    job = wait_job(setup)
    assert job["state"] == "failed" and "ollama.com/download" in job["error"]


def test_an_installed_but_stopped_ollama_is_started_once(fake, monkeypatch):
    fake.running = False
    started = []
    monkeypatch.setattr(ai_setup, "ollama_program", lambda: "ollama.exe")

    def start(self):
        started.append(True)
        fake.running = True

    monkeypatch.setattr(ai_setup.Setup, "_start_or_install_ollama", start)
    ready = []
    setup = ai_setup.Setup(env={}, on_ready=lambda: ready.append(True))
    setup.ensure_running()
    setup.ensure_running()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not ready:
        time.sleep(0.02)
    assert started == [True] and ready == [True]


def test_the_download_bar_adds_up_every_part_of_the_model(fake, monkeypatch):
    seen = []
    lines = [
        {"status": "pulling manifest"},
        {"status": "pulling a", "digest": "sha256:a", "total": 2_000_000_000, "completed": 1_000_000_000},
        {"status": "pulling a", "digest": "sha256:a", "total": 2_000_000_000, "completed": 2_000_000_000},
        {"status": "pulling b", "digest": "sha256:b", "total": 1_500_000_000, "completed": 500_000_000},
        {"status": "success"},
    ]

    class Response:
        def __enter__(self):
            return iter([json.dumps(line).encode() + b"\n" for line in lines])

        def __exit__(self, *exc):
            fake.models.append("qwen3.5:4b")
            return False

    monkeypatch.setattr(ai_setup.urllib.request, "urlopen", lambda request, timeout=None: Response())
    setup = ai_setup.Setup(env={})
    original = setup._set
    monkeypatch.setattr(setup, "_set", lambda **v: (seen.append(v), original(**v)))
    setup._pull("qwen3.5:4b")
    done = [v["done"] for v in seen]
    totals = [v["total"] for v in seen]
    assert done == sorted(done) == [1_000_000_000, 2_000_000_000, 2_500_000_000]
    # Never below the known size of the model, so the bar does not jump back.
    assert totals == [3_400_000_000, 3_400_000_000, 3_500_000_000]


def test_a_failing_assistant_does_not_undo_the_installation(fake, monkeypatch):
    monkeypatch.setattr(ai_setup.Setup, "_pull", lambda self, model: fake.models.append(model))

    def ready():
        raise RuntimeError("Working outside of request context")

    setup = ai_setup.Setup(env={}, on_ready=ready)
    setup.install("qwen3.5:2b")
    job = wait_job(setup)
    assert job["state"] == "done" and job["error"] is None
