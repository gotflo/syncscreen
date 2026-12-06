"""Providers (Ollama, OpenAI-compatible, Claude) and their selection, against
fake servers on 127.0.0.1 and a fake Anthropic client: no model, no paid call."""
from __future__ import annotations

import base64
import copy
import json
from types import SimpleNamespace

import pytest

from ai_fakes import JPEG, FakeHttp, FakeRoom
from syncscreen.ai import providers
from syncscreen.ai.providers import (
    AnthropicProvider,
    Call,
    ModelMissing,
    OllamaProvider,
    OpenAIProvider,
    Outcome,
    ProviderError,
    ProviderUnavailable,
    is_local_url,
    ollama_url,
    select_provider,
)
from syncscreen.ai.tools import tool_specs
from syncscreen.assistant import Assistant


@pytest.fixture
def http():
    server = FakeHttp()
    yield server
    server.close()


CAPS = {"qwen3.5:9b": ["completion", "tools", "vision", "thinking"], "llama3.2:1b": ["completion", "tools"],
        "nomic-embed-text:latest": ["embedding"], "gemma4:cloud": ["completion", "tools", "vision"]}


def ollama_routes(http, models):
    http.routes[("GET", "/api/tags")] = lambda body: (200, {"models": models})
    http.routes[("POST", "/api/show")] = lambda body: (200, {"capabilities": CAPS.get(body["model"], [])})


def chat(message, done_reason="stop"):
    return lambda body: (200, {"model": body["model"], "message": {"role": "assistant", **message},
                               "done": True, "done_reason": done_reason})


@pytest.fixture
def no_claude(monkeypatch):
    monkeypatch.setattr(providers, "anthropic_has_credentials", lambda env: False)


# --- selection ------------------------------------------------------------------------


def test_auto_prefers_the_best_installed_local_model(http):
    ollama_routes(http, [{"name": "nomic-embed-text:latest"}, {"name": "llama3.2:1b"}, {"name": "qwen3.5:9b"},
                         {"name": "gemma4:cloud", "remote_host": "https://ollama.com"}])
    provider = select_provider({"SYNCSCREEN_AI_URL": http.url})
    assert isinstance(provider, OllamaProvider)
    assert provider.describe() == {"provider": "ollama", "model": "qwen3.5:9b", "url": http.url, "local": True,
                                   "vision": True, "privacy": "local"}
    assert provider.think is False  # short commands: no thinking by default


def test_auto_takes_the_model_that_fits_the_graphics_card(http, monkeypatch):
    from syncscreen.ai import setup

    monkeypatch.setitem(CAPS, "qwen3.5:4b", ["completion", "tools", "vision", "thinking"])
    ollama_routes(http, [{"name": "qwen3.5:9b"}, {"name": "qwen3.5:4b"}, {"name": "llama3.2:1b"}])
    monkeypatch.setattr(setup, "this_gpu", lambda: {"name": "RTX 4060 Laptop GPU", "memory_gb": 8.0})
    assert select_provider({"SYNCSCREEN_AI_URL": http.url}).model == "qwen3.5:4b"
    monkeypatch.setattr(setup, "this_gpu", lambda: {"name": "RTX 4090", "memory_gb": 24.0})
    assert select_provider({"SYNCSCREEN_AI_URL": http.url}).model == "qwen3.5:9b"
    # Asked by name: always that one.
    monkeypatch.setattr(setup, "this_gpu", lambda: None)
    assert select_provider({"SYNCSCREEN_AI_URL": http.url, "SYNCSCREEN_AI_MODEL": "qwen3.5:9b"}).model == "qwen3.5:9b"


def test_auto_takes_any_tool_model_but_never_a_cloud_one_unasked(http):
    ollama_routes(http, [{"name": "gemma4:cloud", "remote_host": "https://ollama.com"}, {"name": "llama3.2:1b"}])
    provider = select_provider({"SYNCSCREEN_AI_URL": http.url})
    assert provider.model == "llama3.2:1b" and provider.vision is False and provider.think is None
    asked = select_provider({"SYNCSCREEN_AI_URL": http.url, "SYNCSCREEN_AI_MODEL": "gemma4:cloud"})
    assert asked.local is False and asked.describe()["privacy"] == "online"


def test_auto_never_goes_online(http, monkeypatch):
    """Even with an Anthropic key, auto stays local and explains how to install a model."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-used")
    ollama_routes(http, [{"name": "nomic-embed-text:latest"}, {"name": "gemma4:cloud", "remote_host": "x"}])
    with pytest.raises(ProviderUnavailable, match="no model that can call tools") as found:
        select_provider({"SYNCSCREEN_AI_URL": http.url, "ANTHROPIC_API_KEY": "test-key-not-used"})
    assert "ollama pull qwen3.5:9b" in str(found.value) and "SYNCSCREEN_AI_PROVIDER=anthropic" in str(found.value)


def test_unreachable_ollama_gives_the_install_steps(monkeypatch):
    def down(url, timeout=1.0):
        raise ProviderUnavailable("127.0.0.1:11434 is unreachable")
    monkeypatch.setattr(providers, "ollama_models", down)
    with pytest.raises(ProviderUnavailable) as found:
        select_provider({})
    assert str(found.value) == providers.NO_MODEL


def test_missing_named_local_model_never_falls_back(http):
    ollama_routes(http, [{"name": "llama3.2:1b"}])
    with pytest.raises(ModelMissing, match="ollama pull qwen3.5:9b"):
        select_provider({"SYNCSCREEN_AI_URL": http.url, "SYNCSCREEN_AI_MODEL": "qwen3.5:9b"})


def test_explicit_providers():
    claude = select_provider({"SYNCSCREEN_AI_PROVIDER": "anthropic", "SYNCSCREEN_AI_EFFORT": "medium"})
    assert isinstance(claude, AnthropicProvider) and claude.effort == "medium"
    openai = select_provider({"SYNCSCREEN_AI_PROVIDER": "openai", "SYNCSCREEN_AI_URL": "http://127.0.0.1:1234/v1",
                              "SYNCSCREEN_AI_MODEL": "qwen3.5-9b", "SYNCSCREEN_AI_VISION": "1"})
    assert isinstance(openai, OpenAIProvider) and openai.vision and openai.local
    remote = OpenAIProvider("gpt-6.2-astra", "https://api.openai.com/v1")
    assert remote.describe()["privacy"] == "online"
    with pytest.raises(ProviderUnavailable, match="SYNCSCREEN_AI_URL"):
        select_provider({"SYNCSCREEN_AI_PROVIDER": "openai"})
    with pytest.raises(ProviderUnavailable, match="off"):
        select_provider({"SYNCSCREEN_AI_PROVIDER": "off"})
    with pytest.raises(ProviderUnavailable, match="Unknown"):
        select_provider({"SYNCSCREEN_AI_PROVIDER": "magic"})


def test_urls():
    assert ollama_url({}) == "http://127.0.0.1:11434"
    assert ollama_url({"OLLAMA_HOST": "0.0.0.0:11500"}) == "http://127.0.0.1:11500"
    assert ollama_url({"SYNCSCREEN_AI_URL": "http://192.168.1.30:11434/"}) == "http://192.168.1.30:11434"
    assert is_local_url("http://localhost:1234/v1") and is_local_url("http://192.168.1.30:8000")
    assert not is_local_url("https://api.anthropic.com") and not is_local_url("http://8.8.8.8")


# --- Ollama ----------------------------------------------------------------------------


def test_ollama_tool_loop_with_an_image(http):
    room = FakeRoom()
    http.routes[("POST", "/api/chat")] = [
        chat({"content": "", "tool_calls": [{"function": {"name": "look_at_screen", "arguments": {"station": "2"}}}]}),
        chat({"content": "A flight simulator."}),
    ]
    provider = OllamaProvider("qwen3.5:9b", http.url, vision=True, think=False, keep_alive="2m")
    answer = Assistant(room, provider=provider).ask("que montre le PC 2 ?")
    assert answer == {"reply": "A flight simulator.", "stop_reason": "end_turn", "handled_by": "model",
                      "actions": [{"tool": "look_at_screen", "ok": True, "summary": "looked at PC-SIM",
                                   "params": {"station": "10.0.0.2:5000", "name": "PC-SIM", "screen": None,
                                              "blind": False}}]}
    first, second = http.bodies("/api/chat")
    assert first["stream"] is False and first["think"] is False and first["keep_alive"] == "2m"
    assert first["options"]["num_ctx"] == 8192
    assert first["messages"][0]["role"] == "system"
    assert first["tools"][0]["type"] == "function" and "parameters" in first["tools"][0]["function"]
    tool_message, image_message = second["messages"][-2:]
    assert tool_message == {"role": "tool", "tool_name": "look_at_screen", "content": "Current image of PC-SIM."}
    assert image_message["role"] == "user" and base64.b64decode(image_message["images"][0]) == JPEG
    assert second["messages"][-3]["tool_calls"][0]["function"]["name"] == "look_at_screen"


def test_ollama_string_arguments_and_errors(http):
    http.routes[("POST", "/api/chat")] = [
        chat({"content": "", "tool_calls": [{"function": {"name": "add_marker", "arguments": "{oops"}}]}),
        chat({"content": "Sorry."}),
        lambda body: (404, {"error": "model 'qwen3.5:9b' not found"}),
    ]
    assistant = Assistant(FakeRoom(), provider=OllamaProvider("qwen3.5:9b", http.url))
    answer = assistant.ask("note this moment")
    assert answer["actions"][0]["ok"] is False and "not valid JSON" in answer["actions"][0]["summary"]
    assert http.bodies("/api/chat")[1]["messages"][-1]["content"].startswith("Error:")
    with pytest.raises(ProviderError, match="ollama pull qwen3.5:9b"):
        assistant.ask("again")


def test_ollama_without_vision_gets_a_text_note(http):
    room = FakeRoom()
    http.routes[("POST", "/api/chat")] = [
        chat({"content": "", "tool_calls": [{"function": {"name": "look_at_screen", "arguments": {"station": "1"}}}]}),
        chat({"content": "I cannot see screens."}),
    ]
    Assistant(room, provider=OllamaProvider("llama3.2:1b", http.url, vision=False)).ask("look")
    second = http.bodies("/api/chat")[1]
    assert "cannot see images" in second["messages"][-1]["content"]
    assert "images" not in second["messages"][-1]
    assert not [c for c in room.calls if c[0] == "preview"]
    assert "cannot see images" in second["messages"][0]["content"]  # system prompt


# --- OpenAI-compatible -----------------------------------------------------------------


def completion(message, finish="stop"):
    return lambda body: (200, {"choices": [{"index": 0, "message": {"role": "assistant", **message},
                                            "finish_reason": finish}]})


def test_openai_compatible_loop(http):
    room = FakeRoom()
    http.routes[("POST", "/v1/chat/completions")] = [
        completion({"content": None, "tool_calls": [
            {"id": "call_a", "type": "function", "function": {"name": "show_source", "arguments": '{"source": "2"}'}},
            {"id": "call_b", "type": "function", "function": {"name": "look_at_screen",
                                                              "arguments": '{"station": "2"}'}}]}, "tool_calls"),
        completion({"content": "Showing PC-SIM."}),
    ]
    provider = OpenAIProvider("qwen3.5-9b", f"{http.url}/v1", api_key="test-key", vision=True)
    answer = Assistant(room, provider=provider, fast_path=False).ask("show 2")
    assert answer["reply"] == "Showing PC-SIM." and [a["tool"] for a in answer["actions"]] == [
        "show_source", "look_at_screen"]
    request = [r for r in http.requests if r["path"] == "/v1/chat/completions"][1]
    assert request["headers"]["Authorization"] == "Bearer test-key"
    messages = request["body"]["messages"]
    assert messages[-4]["tool_calls"][0]["function"]["arguments"] == '{"source": "2"}'
    assert messages[-3] == {"role": "tool", "tool_call_id": "call_a", "content": "Now showing PC-SIM."}
    assert messages[-2]["tool_call_id"] == "call_b"
    assert messages[-1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_openai_refusal_and_empty_answer(http):
    http.routes[("POST", "/v1/chat/completions")] = [
        completion({"content": None, "refusal": "No."}),
        lambda body: (200, {"choices": []}),
    ]
    provider = OpenAIProvider("m", f"{http.url}/v1")
    assistant = Assistant(FakeRoom(), provider=provider)
    answer = assistant.ask("something")
    assert answer["stop_reason"] == "refusal" and "declined" in answer["reply"]
    with pytest.raises(ProviderError, match="no answer"):
        assistant.ask("again")


# --- Claude ----------------------------------------------------------------------------


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        # Keep what was sent at call time, as the real SDK serializes it.
        self.calls.append(copy.deepcopy(kwargs))
        return self.responses.pop(0)


def fake_client(responses):
    messages = FakeMessages(responses)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def tool_use(name, args, block_id="toolu_1"):
    return SimpleNamespace(stop_reason="tool_use",
                           content=[SimpleNamespace(type="tool_use", id=block_id, name=name, input=args)])


def text(reply, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=reply)])


def test_claude_request_format():
    client, messages = fake_client([tool_use("look_at_screen", {"station": "this pc"}), text("A test pattern.")])
    provider = AnthropicProvider(client_factory=lambda: client)
    answer = Assistant(FakeRoom(), provider=provider).ask("what is on my screen?")
    assert answer["reply"] == "A test pattern."
    first, second = messages.calls
    assert first["model"] == "claude-opus-5-5" and first["fallbacks"] == "default"
    assert first["betas"] == ["server-side-fallback-2026-07-01"] and first["output_config"] == {"effort": "low"}
    assert first["tools"][0]["input_schema"]["type"] == "object"
    result = second["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "toolu_1"
    assert result["content"][0]["source"]["media_type"] == "image/jpeg"
    assert second["messages"][-2]["content"][0].type == "tool_use"  # replayed unchanged


def test_claude_messages_from_a_neutral_history():
    history = [
        {"role": "user", "text": "hi"},
        {"role": "assistant", "text": "Let me look.", "calls": [Call("c1", "get_state", {})], "raw": None},
        {"role": "tool", "results": [Outcome("c1", "get_state", "Error: boom", is_error=True)]},
    ]
    messages = AnthropicProvider._messages(history)
    assert messages[1]["content"] == [{"type": "text", "text": "Let me look."},
                                      {"type": "tool_use", "id": "c1", "name": "get_state", "input": {}}]
    assert messages[2]["content"][0] == {"type": "tool_result", "tool_use_id": "c1", "content": "Error: boom",
                                         "is_error": True}


def test_tool_specs_serialize():
    assert json.loads(json.dumps(tool_specs()))[0]["name"] == "get_state"
