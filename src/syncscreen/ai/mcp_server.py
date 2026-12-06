"""MCP server: lets any MCP client drive a running SyncScreen.

Claude Code, Claude Desktop, LangChain (``langchain-mcp-adapters``) or an
agent built on a local Ollama model can then start, show, stop, mark, plan
and look at screens with the same tools as the built-in assistant.

The server does not import the control room. It talks to the SyncScreen of
this PC over its local HTTP API (requests from 127.0.0.1 need no signature):

* ``GET /api/assistant/tools`` gives ``{"tools": [{name, description, input_schema}]}``;
* ``POST /api/assistant/tool`` with ``{"name", "arguments"}`` runs one tool and
  gives ``{"ok", "text", "summary", "image", "media_type"}`` (image in base64 JPEG).

Install the official SDK with ``pip install "syncscreen[mcp]"`` (``mcp`` 2.x),
start SyncScreen, then register the server, for example in Claude Code::

    claude mcp add syncscreen -- syncscreen mcp

The transport is stdio: nothing is opened on the network.
"""
from __future__ import annotations

import logging
from typing import Any

from syncscreen import __version__
from syncscreen.ai.providers import ProviderError, ProviderUnavailable, http_json
from syncscreen.ai.tools import tool_specs

log = logging.getLogger(__name__)

SERVER_NAME = "syncscreen"
INSTRUCTIONS = ("Drives SyncScreen, which records the screens of several computers of a local network on a "
                "common clock. Call get_state first. A source is one screen of one station "
                "('<station id>#<screen index>'). Only start or stop a recording when the user asks for it.")


class SyncScreenClient:
    """The local HTTP API of a running SyncScreen, as a tool provider."""

    def __init__(self, port: int = 5000, host: str = "127.0.0.1", timeout: float = 60.0):
        self.base = f"http://{host}:{int(port)}"
        self.timeout = timeout

    def specs(self) -> list[dict[str, Any]]:
        """Tools offered by the running SyncScreen (the built-in list if it does not answer)."""
        try:
            data = http_json("GET", f"{self.base}/api/assistant/tools", timeout=5)
            tools = data.get("tools") if isinstance(data, dict) else None
            if isinstance(tools, list) and tools:
                return tools
        except (ProviderError, ProviderUnavailable) as exc:
            log.warning("Tool list not read from SyncScreen: %s", exc)
        return tool_specs()

    def call_json(self, name: str, arguments: Any = None) -> dict[str, Any]:
        """Run one tool. Never raises: failures come back as ``ok: false``."""
        try:
            data = http_json("POST", f"{self.base}/api/assistant/tool",
                             {"name": name, "arguments": arguments or {}}, timeout=self.timeout)
        except ProviderUnavailable:
            text = f"SyncScreen does not answer on {self.base}: start it with `syncscreen serve`."
            return {"ok": False, "text": f"Error: {text}", "summary": text, "image": None}
        except ProviderError as exc:
            return {"ok": False, "text": f"Error: {exc}", "summary": str(exc), "image": None}
        if not isinstance(data, dict):
            return {"ok": False, "text": "Error: invalid answer from SyncScreen", "summary": "invalid answer",
                    "image": None}
        return data


def result_content(types: Any, result: dict[str, Any]) -> list[Any]:
    """MCP content blocks for one tool result."""
    content = [types.TextContent(type="text", text=str(result.get("text") or ""))]
    if result.get("image"):
        content.append(types.ImageContent(type="image", data=result["image"],
                                          mime_type=result.get("media_type") or "image/jpeg"))
    return content


def build_server(client: SyncScreenClient) -> Any:
    """The MCP server (official SDK, 2.x low-level API) over ``client``."""
    import anyio
    import mcp.types as types
    from mcp.server.lowlevel import Server

    async def list_tools(ctx: Any, params: Any) -> Any:
        specs = await anyio.to_thread.run_sync(client.specs)
        return types.ListToolsResult(tools=[
            types.Tool(name=s["name"], description=s.get("description"), input_schema=s["input_schema"])
            for s in specs])

    async def call_tool(ctx: Any, params: Any) -> Any:
        result = await anyio.to_thread.run_sync(client.call_json, params.name, params.arguments or {})
        return types.CallToolResult(content=result_content(types, result), is_error=not result.get("ok", False))

    return Server(SERVER_NAME, version=__version__, instructions=INSTRUCTIONS,
                  on_list_tools=list_tools, on_call_tool=call_tool)


def run_mcp(port: int = 5000, host: str = "127.0.0.1") -> int:
    """Serve MCP over stdio for the SyncScreen listening on ``host:port``.
    Blocks until the client closes the connection. Logs go to stderr only."""
    try:
        import anyio
        from mcp.server.stdio import stdio_server

        server = build_server(SyncScreenClient(port, host))
    except ImportError as exc:
        raise RuntimeError('The MCP server needs the optional dependency: pip install "syncscreen[mcp]"') from exc
    except TypeError as exc:  # an mcp 1.x SDK: handlers were registered with decorators
        raise RuntimeError('The MCP server needs mcp 2.x: pip install -U "syncscreen[mcp]"') from exc

    async def main() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    anyio.run(main)
    return 0
