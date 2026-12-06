"""LangChain adapter: built from the registry, with a stand-in for
langchain-core (and with the real one when it is installed)."""
from __future__ import annotations

import sys
import types as pytypes

import pytest

from ai_fakes import FakeRoom
from syncscreen.ai.langchain_tools import build_langchain_tools
from syncscreen.ai.tools import Toolbox


class _ToolException(Exception):
    pass


class _StructuredTool:
    @classmethod
    def from_function(cls, func, name, description, args_schema, infer_schema, handle_tool_error):
        tool = cls()
        tool.func, tool.name, tool.description, tool.args_schema = func, name, description, args_schema
        tool.handle_tool_error = handle_tool_error
        return tool


@pytest.fixture
def fake_langchain(monkeypatch):
    tools_module = pytypes.ModuleType("langchain_core.tools")
    tools_module.StructuredTool = _StructuredTool
    tools_module.ToolException = _ToolException
    package = pytypes.ModuleType("langchain_core")
    package.tools = tools_module
    monkeypatch.setitem(sys.modules, "langchain_core", package)
    monkeypatch.setitem(sys.modules, "langchain_core.tools", tools_module)


def test_tools_from_the_registry(fake_langchain):
    room = FakeRoom()
    tools = {t.name: t for t in build_langchain_tools(Toolbox(room))}
    assert tools["show_source"].args_schema["required"] == ["source"]
    assert tools["show_source"].handle_tool_error is True
    assert tools["show_source"].func(source="2") == "Now showing PC-SIM."
    content = tools["look_at_screen"].func(station="1")
    assert content[0]["type"] == "text" and content[1]["type"] == "image"
    assert content[1]["mime_type"] == "image/jpeg"
    with pytest.raises(_ToolException, match="No recording|Markers need"):
        tools["add_marker"].func(label="x")


def test_missing_dependency(monkeypatch):
    monkeypatch.setitem(sys.modules, "langchain_core", None)
    monkeypatch.setitem(sys.modules, "langchain_core.tools", None)
    with pytest.raises(RuntimeError, match=r"syncscreen\[langchain\]"):
        build_langchain_tools(Toolbox(FakeRoom()))


def test_with_real_langchain_core():
    pytest.importorskip("langchain_core")
    room = FakeRoom()
    tools = {t.name: t for t in build_langchain_tools(Toolbox(room))}
    assert tools["show_source"].invoke({"source": "PC-SIM"}) == "Now showing PC-SIM."
    assert tools["get_state"].invoke({}).startswith("{")
    assert tools["add_marker"].invoke({"label": "x"}).startswith("Error: Markers need")
