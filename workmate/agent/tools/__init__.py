"""Built-in tools.  build_registry() returns every tool WorkMate may use."""
from __future__ import annotations

from .base import PermissionDenied, Tool, ToolError, ToolRegistry, ToolResult, ToolRunner


def build_registry() -> ToolRegistry:
    from . import browser, desktop, documents, files, memory_tools, office, screen, system
    reg = ToolRegistry()
    for module in (files, documents, office, memory_tools, screen, desktop, system, browser):
        for tool in module.TOOLS:
            reg.register(tool)
    return reg


__all__ = ["build_registry", "PermissionDenied", "Tool", "ToolError", "ToolRegistry", "ToolResult", "ToolRunner"]
