"""LangChain tools built from the SyncScreen tool registry (optional).

``pip install "syncscreen[langchain]"`` installs ``langchain-core``. Any
LangChain chat model that calls tools (``ChatOllama``, ``ChatAnthropic``,
``ChatOpenAI``...) can then drive SyncScreen::

    from syncscreen.ai.langchain_tools import build_langchain_tools
    from syncscreen.ai.mcp_server import SyncScreenClient

    tools = build_langchain_tools(SyncScreenClient(port=5000))   # a running SyncScreen
    model = ChatOllama(model="qwen3.5:9b").bind_tools(tools)

``target`` is either a ``Toolbox`` (in the SyncScreen process) or a
``SyncScreenClient`` (over the local HTTP API). Both offer ``specs()`` and
``call_json(name, arguments)``.
"""
from __future__ import annotations

from typing import Any


def _content(result: dict[str, Any]) -> Any:
    text = str(result.get("text") or "")
    if not result.get("image"):
        return text
    # Standard LangChain content blocks: chat model integrations turn them into
    # their own image format.
    return [{"type": "text", "text": text},
            {"type": "image", "base64": result["image"], "mime_type": result.get("media_type") or "image/jpeg"}]


def build_langchain_tools(target: Any) -> list[Any]:
    """One ``StructuredTool`` per SyncScreen tool. Tool errors are returned to
    the model as text (``handle_tool_error``) so it can react."""
    try:
        from langchain_core.tools import StructuredTool, ToolException
    except ImportError as exc:
        raise RuntimeError('LangChain tools need the optional dependency: pip install "syncscreen[langchain]"') \
            from exc

    def make(name: str):
        def run(**arguments: Any) -> Any:
            result = target.call_json(name, arguments)
            if not result.get("ok", False):
                raise ToolException(str(result.get("text") or "Error"))
            return _content(result)
        return run

    return [StructuredTool.from_function(func=make(spec["name"]), name=spec["name"],
                                         description=spec["description"], args_schema=spec["input_schema"],
                                         infer_schema=False, handle_tool_error=True)
            for spec in target.specs()]
