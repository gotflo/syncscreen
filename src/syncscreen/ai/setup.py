"""Install the local AI on demand, from the page.

SyncScreen ships without any model, so the package stays a few megabytes.
On a PC where the assistant should understand free sentences, one click
installs Ollama (Windows, through winget) and downloads the model suited to
that PC. Simple commands work without any of this.

Everything stays on the PC: Ollama keeps its models in its own folder
(``~/.ollama/models``), never in SyncScreen's folders.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

from syncscreen.ai.providers import DETECT_TIMEOUT, http_json, ollama_url

log = logging.getLogger(__name__)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OLLAMA_DOWNLOAD = "https://ollama.com/download"
WINGET_ID = "Ollama.Ollama"
WARM_TIMEOUT = 600.0

# Model by graphics memory. Sizes are the downloads listed by Ollama.
MODELS = {
    "qwen3.5:9b": {"size_gb": 6.6, "min_vram_gb": 10.0},
    "qwen3.5:4b": {"size_gb": 3.4, "min_vram_gb": 5.0},
    "qwen3.5:2b": {"size_gb": 2.7, "min_vram_gb": 0.0},
}


def gpu() -> dict[str, Any] | None:
    """Name and memory of the NVIDIA graphics card, if any."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    line = (out.stdout or "").strip().splitlines()[:1]
    if out.returncode != 0 or not line:
        return None
    name, _, memory = line[0].rpartition(",")
    try:
        return {"name": name.strip(), "memory_gb": round(float(memory) / 1024, 1)}
    except ValueError:
        return None


_card: list[dict[str, Any] | None] = []


def this_gpu() -> dict[str, Any] | None:
    """gpu(), asked once: the graphics card does not change while SyncScreen runs."""
    if not _card:
        _card.append(gpu())
    return _card[0]


def too_big(model: str, card: dict[str, Any] | None) -> bool:
    """A known model that needs more graphics memory than the card has. With
    8 GB, qwen3.5:9b fills 7.3 GB and leaves too little for screen capture."""
    spec = MODELS.get(model)
    return spec is not None and ((card or {}).get("memory_gb") or 0.0) < spec["min_vram_gb"]


def too_big_here(model: str) -> bool:
    return too_big(model, this_gpu())


def recommend(card: dict[str, Any] | None) -> dict[str, Any]:
    """The model for this PC: the largest one that fits in graphics memory
    with room left for screen capture, else the small one on the processor."""
    memory = (card or {}).get("memory_gb") or 0.0
    for name, spec in MODELS.items():
        if memory >= spec["min_vram_gb"]:
            where = "graphics card" if memory and spec["min_vram_gb"] else "processor"
            return {"model": name, "size_gb": spec["size_gb"], "runs_on": where}
    return {"model": "qwen3.5:2b", "size_gb": MODELS["qwen3.5:2b"]["size_gb"], "runs_on": "processor"}


def ollama_program() -> str | None:
    """Path of the Ollama program, installed or not on the PATH."""
    found = shutil.which("ollama")
    if found:
        return found
    if platform.system() == "Windows":
        candidate = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
        if os.path.isfile(candidate):
            return candidate
    return None


class Setup:
    """State of the local AI on this PC, and the two installation steps."""

    def __init__(self, env: Mapping[str, str] | None = None, on_ready: Any = None):
        self._env = dict(os.environ if env is None else env)
        self.url = ollama_url(self._env)
        self.on_ready = on_ready
        self._lock = threading.Lock()
        self._job: dict[str, Any] = {"state": "idle", "step": None, "model": None, "done": 0, "total": 0,
                                     "error": None}
        self._gpu: dict[str, Any] | None = None
        self._gpu_checked = False
        self._started_once = False

    # --- state ----------------------------------------------------------------------

    def _running(self) -> str | None:
        try:
            return str(http_json("GET", f"{self.url}/api/version", timeout=DETECT_TIMEOUT).get("version") or "?")
        except (RuntimeError, OSError, ValueError, AttributeError):  # not running, or not yet answering
            return None

    def _models(self) -> list[str]:
        try:
            data = http_json("GET", f"{self.url}/api/tags", timeout=DETECT_TIMEOUT)
        except (RuntimeError, OSError, ValueError):
            return []
        return [str(m.get("name")) for m in data.get("models") or [] if isinstance(m, dict) and m.get("name")]

    def status(self) -> dict[str, Any]:
        if not self._gpu_checked:
            self._gpu, self._gpu_checked = gpu(), True
        version = self._running()
        with self._lock:
            job = dict(self._job)
        return {
            "ollama": {"installed": bool(version or ollama_program()), "running": bool(version), "version": version,
                       "url": self.url, "download": OLLAMA_DOWNLOAD},
            "can_install": platform.system() == "Windows" and bool(shutil.which("winget")),
            "models": self._models() if version else [],
            "gpu": self._gpu,
            "recommended": recommend(self._gpu),
            "job": job,
        }

    def _set(self, **values: Any) -> None:
        with self._lock:
            self._job.update(values)

    def ensure_running(self) -> None:
        """Ollama installed but not started (after a restart of the PC): start
        it in the background, once, so the assistant finds its model again."""
        with self._lock:
            if self._started_once or self._job["state"] == "running":
                return
            self._started_once = True
        if ollama_program() and not self._running():
            threading.Thread(target=self._start_quietly, name="ai-start", daemon=True).start()

    def _start_quietly(self) -> None:
        try:
            self._start_or_install_ollama()
        except Exception as exc:  # noqa: BLE001 - the page shows the setup state
            log.info("Ollama could not be started: %s", exc)
            return
        self._ready()

    def busy(self) -> bool:
        with self._lock:
            return self._job["state"] == "running"

    # --- steps ----------------------------------------------------------------------

    def install(self, model: str | None = None) -> dict[str, Any]:
        """Install what is missing: Ollama, then the model. Runs in the background."""
        model = model or recommend(gpu()).get("model")
        if model not in MODELS:
            raise ValueError(f"Unknown model {model}: choose one of {', '.join(MODELS)}")
        if self.busy():
            raise RuntimeError("An installation is already running")
        self._set(state="running", step="ollama", model=model, done=0, total=0, error=None)
        threading.Thread(target=self._install, args=(model,), name="ai-setup", daemon=True).start()
        return self.status()

    def _install(self, model: str) -> None:
        try:
            if not self._running():
                self._start_or_install_ollama()
            self._set(step="model")
            if model not in self._models():
                self._pull(model)
            self._set(step="load")
            self._warm(model)
        except Exception as exc:  # noqa: BLE001 - shown on the page
            log.warning("Local AI installation failed: %s", exc)
            self._set(state="failed", error=str(exc))
            return
        self._ready()
        self._set(state="done", step=None)

    def _ready(self) -> None:
        """Tell the assistant its model is there. Its own failure does not undo the installation."""
        if self.on_ready:
            try:
                self.on_ready()
            except Exception as exc:  # noqa: BLE001 - the assistant finds the model at the next question
                log.warning("The assistant could not look for the new model: %s", exc)

    def _start_or_install_ollama(self) -> None:
        program = ollama_program()
        if program is None:
            if platform.system() != "Windows" or not shutil.which("winget"):
                raise RuntimeError(f"Install Ollama from {OLLAMA_DOWNLOAD}, then try again")
            # The official package, installed for this user only, without any window.
            result = subprocess.run(
                ["winget", "install", "--id", WINGET_ID, "-e", "--silent", "--accept-package-agreements",
                 "--accept-source-agreements", "--disable-interactivity"],
                capture_output=True, text=True, timeout=1800, creationflags=NO_WINDOW)
            program = ollama_program()
            if program is None:
                tail = (result.stdout or result.stderr or "").strip().splitlines()[-1:]
                raise RuntimeError("Ollama could not be installed" + (f": {tail[0]}" if tail else ""))
        if not self._running():
            subprocess.Popen([program, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=NO_WINDOW)
        for _ in range(60):
            if self._running():
                return
            time.sleep(0.5)
        raise RuntimeError("Ollama is installed but does not answer: start it, then try again")

    def _warm(self, model: str) -> None:
        """Load the model once, so "ready" means it answers at once. The first
        load reads the whole model from the disk and can take minutes."""
        try:
            http_json("POST", f"{self.url}/api/generate", {"model": model}, timeout=WARM_TIMEOUT)
        except (RuntimeError, OSError, ValueError) as exc:  # the model still loads at the first question
            log.info("The model %s could not be loaded in advance: %s", model, exc)

    def _pull(self, model: str) -> None:
        """Download a model through Ollama, with its progress."""
        request = urllib.request.Request(f"{self.url}/api/pull", data=json.dumps({"model": model}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        # Ollama reports each part of the model on its own: the bar adds them
        # up, against the known size until every part has been announced.
        parts: dict[str, tuple[int, int]] = {}
        expected = int(MODELS.get(model, {}).get("size_gb", 0) * 1e9)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 - local Ollama URL
                for line in response:
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    if event.get("error"):
                        raise RuntimeError(str(event["error"]))
                    if event.get("total") and event.get("digest"):
                        parts[str(event["digest"])] = (int(event.get("completed") or 0), int(event["total"]))
                        done = sum(c for c, _ in parts.values())
                        self._set(done=done, total=max(sum(n for _, n in parts.values()), expected, done))
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Ollama did not answer: {exc.reason}") from None
        if model not in self._models():
            raise RuntimeError(f"The model {model} was not installed")
