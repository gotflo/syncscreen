"""MCP bridge: the HTTP client to a running SyncScreen (fake server on
127.0.0.1), and the server handlers built on a stand-in for the ``mcp`` SDK."""
from __future__ import annotations

import sys
import types as pytypes
from dataclasses import dataclass, field
from typing import Any

import pytest

from ai_fakes import FakeHttp, FakeRoom
from syncscreen.ai import mcp_server
from syncscreen.ai.mcp_server import SyncScreenClient, build_server, result_content, run_mcp
from syncscreen.ai.tools import Toolbox, tool_specs


@pytest.fixture
def http():
    server = FakeHttp()
    yield server
    server.close()


def serve_toolbox(http, box):
    """Routes as web.py is expected to wire them."""
    http.routes[("GET", "/api/assistant/tools")] = lambda body: (200, {"tools": box.specs()})
    http.routes[("POST", "/api/assistant/tool")] = lambda body: (200, box.call_json(body["name"], body["arguments"]))


def test_client_lists_and_calls_tools(http):
    room = FakeRoom()
    serve_toolbox(http, Toolbox(room))
    client = SyncScreenClient(port=http.port)
    names = [t["name"] for t in client.specs()]
    assert "show_source" in names and "schedule_recording" not in names
    answer = client.call_json("show_source", {"source": "2"})
    assert answer["ok"] is True and answer["text"] == "Now showing PC-SIM."
    assert room.calls[-1] == ("switch", "10.0.0.2:5000")
    image = client.call_json("look_at_screen", {"station": "1"})
    assert image["image"] and image["media_type"] == "image/jpeg"
    failed = client.call_json("stop_recording")
    assert failed["ok"] is False and failed["text"].startswith("Error:")
    request = http.requests[-1]
    assert request["headers"]["Content-Type"] == "application/json"
    assert "X-SyncScreen-Signature" not in request["headers"]


def test_client_without_the_routes(http):
    client = SyncScreenClient(port=http.port)
    assert [t["name"] for t in client.specs()] == [t["name"] for t in tool_specs()]
    answer = client.call_json("get_state")
    assert answer["ok"] is False and "404" in answer["text"]


def test_client_when_syncscreen_is_not_running(monkeypatch):
    def down(*args, **kwargs):
        raise mcp_server.ProviderUnavailable("unreachable")

    monkeypatch.setattr(mcp_server, "http_json", down)
    answer = SyncScreenClient(port=5999).call_json("get_state")
    assert answer["ok"] is False and "syncscreen serve" in answer["text"]


# --- a stand-in for the mcp SDK (2.x names) ---------------------------------------------


@dataclass
class _TextContent:
    text: str
    type: str = "text"


@dataclass
class _ImageContent:
    data: str
    mime_type: str
    type: str = "image"


@dataclass
class _Tool:
    name: str
    input_schema: dict[str, Any]
    description: str | None = None


@dataclass
class _ListToolsResult:
    tools: list[Any]


@dataclass
class _CallToolResult:
    content: list[Any]
    is_error: bool = False


@dataclass
class _Server:
    name: str
    version: str = ""
    instructions: str | None = None
    on_list_tools: Any = None
    on_call_tool: Any = None
    extra: dict[str, Any] = field(default_factory=dict)


@pytest.fixture
def fake_mcp(monkeypatch):
    types_module = pytypes.SimpleNamespace(TextContent=_TextContent, ImageContent=_ImageContent, Tool=_Tool,
                                           ListToolsResult=_ListToolsResult, CallToolResult=_CallToolResult)
    package = pytypes.ModuleType("mcp")
    package.types = types_module
    lowlevel = pytypes.ModuleType("mcp.server.lowlevel")
    lowlevel.Server = _Server
    server = pytypes.ModuleType("mcp.server")
    server.lowlevel = lowlevel
    for name, module in {"mcp": package, "mcp.types": types_module, "mcp.server": server,
                         "mcp.server.lowlevel": lowlevel}.items():
        monkeypatch.setitem(sys.modules, name, module)
    return types_module


def test_server_handlers(http, fake_mcp):
    anyio = pytest.importorskip("anyio")
    serve_toolbox(http, Toolbox(FakeRoom()))
    server = build_server(SyncScreenClient(port=http.port))
    assert server.name == "syncscreen" and "get_state" in server.instructions

    listed = anyio.run(server.on_list_tools, None, None)
    assert listed.tools[0].name == "get_state" and listed.tools[0].input_schema["type"] == "object"

    params = pytypes.SimpleNamespace(name="look_at_screen", arguments={"station": "2"})
    result = anyio.run(server.on_call_tool, None, params)
    assert result.is_error is False
    assert [c.type for c in result.content] == ["text", "image"]
    assert result.content[1].mime_type == "image/jpeg"

    params = pytypes.SimpleNamespace(name="add_marker", arguments=None)
    result = anyio.run(server.on_call_tool, None, params)
    assert result.is_error is True and "Missing" in result.content[0].text


def test_result_content(fake_mcp):
    assert [c.type for c in result_content(fake_mcp, {"ok": True, "text": "hi"})] == ["text"]


def test_run_mcp_without_the_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, "mcp", None)
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    monkeypatch.setitem(sys.modules, "mcp.server.stdio", None)
    with pytest.raises(RuntimeError, match=r"syncscreen\[mcp\]"):
        run_mcp(5000)
