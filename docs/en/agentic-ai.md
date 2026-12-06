# SyncScreen: local agentic AI

Feasibility study and design. Date: December 6, 2026. The French version (`docs/fr/ia-agentique.md`) has the details.

Legend: [M] measured on the studied PC; [V] verified on a public page (sources at the end); [E] estimate, not measured yet.

## Summary

- A local agent is feasible and worth it. No online model is needed.
- One-click setup in the Assistant panel: Ollama if missing, then the model suited to the graphics card. No model ships with SyncScreen.
- Model for an 8 GB GPU: Qwen3.5 4B (`qwen3.5:4b`, 3.3 GB). On the studied PC it passes all 24 commands during a two-screen recording, in 2.2 s per answer, with 5 GB of graphics memory [M].
- Qwen3.5 9B does slightly worse here (23 of 24), slower (3.2 s), and fills 7.3 of the 8 GB [M]. It is advised from 10 GB.
- PC without an NVIDIA GPU: `qwen3.5:2b` on the processor [E].
- 13 of the 24 test commands need no model at all: a fast path in code answers them in under 1 ms [M].
- Stopping the recording and removing a station always wait for a "yes".

## Studied PC

RTX 4060 Laptop GPU, 8 GB (0.56 GB used at rest); Core i7-13620H; 16 GB RAM; Ollama 0.40.21 with `qwen3.5:4b` and `qwen3.5:9b` [M]. Screen capture also uses this GPU (NVENC).

## Benchmark

`python -m syncscreen.ai.evaluate` runs 24 realistic commands (13 French, 11 English) on an in-memory control room with three stations, and checks the effect (screens, recording, shown source, markers, planned recordings, no extra action), not the wording. Reference answers pass all 24 cases.

```
python -m syncscreen.ai.evaluate --fast-path-only
python -m syncscreen.ai.evaluate --model qwen3.5:9b [--no-fast-path] [--json]
```

Fast path only [M]: 13 / 24 passed, 0 errors, 11 left to the model, median 0.3 ms per message.

With a model [M] (Ollama 0.40.21, thinking off, 8,192 context):

| | `qwen3.5:4b` | `qwen3.5:9b` |
|---|---|---|
| Download | 3.3 GB | 6.6 GB |
| Passed, with the fast path | 24 / 24, during a recording | 23 / 24 |
| Passed, model alone | 22 / 24 | 19 / 24 |
| Time per model answer (median; max) | 2.2 s; 3.5 s | 3.2 s; 6.5 s |
| Generation | 60 tokens/s | 33 tokens/s |
| Graphics memory of the card, peak | 5.0 GB | 7.3 GB |

The 4B run took place during a real recording of two 1080p screens encoded with NVENC; the recording stayed clean (3,003 frames in 100 s, 0.1% repeated). The very first model load after installing Ollama took 117 s, later loads 13 to 15 s, so the setup loads the model once before it says the local AI is ready.

## Candidate models for 8 GB

| Model | Ollama tag | Size | Tool calling | Vision | Speed on RTX 4060 8 GB |
|---|---|---|---|---|---|
| Qwen3.5 9B | `qwen3.5:9b` | 6.6 to 7.6 GB [V1]; 7.1 GB VRAM at 8,192 context [V3] | BFCL-V4 66.1, TAU2-Bench 79.1 [V2] | yes [V1] | 33 to 37 tokens/s (llama.cpp, Q4_K_M) [V3] |
| Qwen3.5 4B | `qwen3.5:4b` | 3.3 to 4.0 GB [V1] | BFCL-V4 50.3, TAU2-Bench 79.9 [V2] | yes [V1] | 60 to 90 tokens/s [E] |
| Qwen3.5 2B | `qwen3.5:2b` | 2.7 to 3.1 GB [V1] | not verified | yes [V1] | for CPU-only PCs |

Larger models (27B, 35B) need a 24 GB GPU; they can run on another PC of the local network (`SYNCSCREEN_AI_URL=http://IP:11434`).

Measured latency (above): 2.2 s per answer with the 4B, 3.2 s with the 9B. The system prompt and the tools (about 2,400 tokens) never change, and the current time travels with the user's message, so Ollama keeps that prefix cached.

## Conclusion

| | Local (Qwen3.5 4B) | Online |
|---|---|---|
| Quality | 24 of 24 commands with the fast path [M] | Better for long plans and fine screen reading [E] |
| Latency | 2 to 4 s; under 1 ms on the fast path [M] | Similar, network dependent [E] |
| Privacy | Nothing leaves the local network | Text and screen images go to the provider |
| Cost | None per request | Paid per token |
| Offline | Yes | No |

- 8 GB GPU: `qwen3.5:4b`. It does at least as well as the 9B on this benchmark, answers faster and leaves 3 GB for capture [M].
- 10 GB or more: `qwen3.5:9b`, better at tool calling on public benchmarks [V2].
- No NVIDIA GPU: `qwen3.5:2b` on the processor [E].
- The setup button follows these rules (`ai/setup.py`). When several models are installed, a known model too large for the card comes after the ones that fit.
- Online only on purpose: `SYNCSCREEN_AI_PROVIDER=anthropic` (`claude-opus-5-5`) or an OpenAI-compatible service. Never chosen automatically.

## Design

Each message goes through: (1) a pending confirmation ("yes" runs it, "no" cancels, anything else drops it); (2) the fast path (`ai/fastpath.py`); (3) the model with 13 tools (`ai/tools.py`, at most 8 steps).

The code does the hard parts for a small model: station and screen names are resolved in code ("PC 2", "this PC", "the simulator PC", "main screen", "both"); arguments are validated with errors that say what to fix; errors go back to the model; SyncScreen itself asks before stopping or removing a station; a station that cannot start is named, and "start without it" works without a model.

`SYNCSCREEN_AI_PROVIDER=auto` (default) only uses a local model; Ollama cloud models are never picked by themselves; `status()["privacy"]` says `local` or `online`. The same tools are offered to other agents through an MCP server (`syncscreen[mcp]`) and LangChain (`syncscreen[langchain]`). Voice commands use faster-whisper `small` int8 on the CPU (`syncscreen[voice]`).

## Sources

- [V1] https://ollama.com/library/qwen3.5
- [V2] https://deepinfra.com/Qwen/Qwen3.5-9B (model card table); https://www.together.ai/models/qwen3-5-9b
- [V3] https://dev.to/plasmon_imp/i-pitted-3-qwen35-models-against-each-other-on-an-rtx-4060-8gb-what-spec-sheets-dont-tell-you-ko0
