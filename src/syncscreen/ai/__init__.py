"""AI layer of SyncScreen: model providers, one tool registry, an MCP server,
an optional LangChain adapter and local voice commands.

Every model and every external agent drives SyncScreen through the same
tools (``syncscreen.ai.tools``). Optional extras: ``ai`` (Claude), ``mcp``,
``langchain`` and ``voice``. Local models need no Python extra: they are
reached over HTTP (Ollama, or any OpenAI-compatible server).
"""
from syncscreen.ai.providers import (
    AnthropicProvider,
    AssistantUnavailable,
    OllamaProvider,
    OpenAIProvider,
    Provider,
    ProviderError,
    ProviderUnavailable,
    select_provider,
)
from syncscreen.ai.tools import TOOLS, Toolbox, ToolResult, tool_specs

__all__ = [
    "TOOLS",
    "AnthropicProvider",
    "AssistantUnavailable",
    "OllamaProvider",
    "OpenAIProvider",
    "Provider",
    "ProviderError",
    "ProviderUnavailable",
    "ToolResult",
    "Toolbox",
    "select_provider",
    "tool_specs",
]
