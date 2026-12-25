"""Tool registry and the single choke point every tool call passes through.

The language model never runs code.  It can only name a registered tool and
give JSON arguments; ToolRunner then
  1. checks stop / pause,
  2. validates the arguments,
  3. asks the PermissionManager (which may ask the user for approval),
  4. writes the audit log,
  5. runs the tool and its verification.
"""
from __future__ import annotations

import json
import logging
import time
import traceback
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from ..control import Cancelled

if TYPE_CHECKING:
    from ..context import ToolContext

log = logging.getLogger(__name__)


class ToolError(Exception):
    """A tool failed in an expected way (message is shown to the user)."""


class PermissionDenied(ToolError):
    pass


@dataclass
class ToolResult:
    value: Any = None
    summary: str = ""
    outputs: list[str] = field(default_factory=list)
    ok: bool = True
    error: str = ""
    verified: bool | None = None
    verify_note: str = ""

    @classmethod
    def failure(cls, error: str) -> "ToolResult":
        return cls(ok=False, error=error, summary=f"Failed: {error}")


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    func: Callable[["ToolContext", dict], ToolResult]
    category: str = "files"
    reads: tuple[str, ...] = ()          # argument names holding paths that are read
    writes: tuple[str, ...] = ()         # argument names holding paths that are written
    needs_control: bool = False          # operates apps / mouse / keyboard / browser
    sensitive: Callable[["ToolContext", dict], str | None] | None = None   # returns approval text
    verify: Callable[["ToolContext", dict, ToolResult], tuple[bool, str]] | None = None
    status: str = ""                     # status line shown while running, e.g. "Reading documents..."

    def schema(self) -> dict:
        return {"type": "function",
                "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}

    def brief(self) -> str:
        props = self.parameters.get("properties", {})
        req = set(self.parameters.get("required", []))
        args = ", ".join(f"{k}{'' if k in req else '?'}: {v.get('type', 'any')}" for k, v in props.items())
        return f"- {self.name}({args}): {self.description}"


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool {tool.name}")
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def catalog(self) -> str:
        return "\n".join(t.brief() for t in self._tools.values())

    def schemas(self, names: list[str] | None = None) -> list[dict]:
        return [t.schema() for t in self._tools.values() if names is None or t.name in names]


def _short(v: Any, n: int = 160) -> str:
    try:
        s = json.dumps(v, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        s = str(v)
    return s if len(s) <= n else s[: n - 1] + "…"


def validate_args(tool: Tool, args: dict) -> dict:
    if not isinstance(args, dict):
        raise ToolError(f"{tool.name}: arguments must be an object")
    props = tool.parameters.get("properties", {})
    missing = [k for k in tool.parameters.get("required", []) if args.get(k) in (None, "", [])]
    if missing:
        raise ToolError(f"{tool.name}: missing {', '.join(missing)}")
    unknown = [k for k in args if k not in props]
    clean = {k: v for k, v in args.items() if k in props}
    if unknown:
        log.debug("Ignoring unknown args for %s: %s", tool.name, unknown)
    for k, spec in props.items():
        if k not in clean or clean[k] is None:
            continue
        t = spec.get("type")
        v = clean[k]
        if t == "array" and not isinstance(v, list):
            clean[k] = [v]
        elif t == "integer" and not isinstance(v, int):
            try:
                clean[k] = int(v)
            except (TypeError, ValueError):
                raise ToolError(f"{tool.name}: {k} must be a whole number")
        elif t == "boolean" and not isinstance(v, bool):
            clean[k] = str(v).lower() in ("1", "true", "yes")
        elif t == "string" and not isinstance(v, str):
            clean[k] = v if isinstance(v, (list, dict)) else str(v)
    return clean


class ToolRunner:
    def __init__(self, registry: ToolRegistry, ctx: "ToolContext"):
        self.registry = registry
        self.ctx = ctx

    def run(self, name: str, args: dict, preauthorized: bool = False) -> ToolResult:
        ctx = self.ctx
        ctx.control.checkpoint()
        tool = self.registry.get(name)
        if tool is None:
            return ToolResult.failure(f"Unknown tool '{name}'")
        try:
            args = validate_args(tool, args or {})
            if not preauthorized:
                ctx.permissions.authorize(tool, args, ctx)
        except PermissionDenied as exc:
            ctx.audit(f"DENIED {name}({_short(args)}): {exc}")
            return ToolResult(ok=False, error=str(exc), summary=f"Not permitted: {exc}", verified=False)
        except ToolError as exc:
            ctx.audit(f"Rejected {name}: {exc}")
            return ToolResult.failure(str(exc))
        ctx.control.checkpoint()
        ctx.audit(f"Run {name}({_short(args)})")
        started = time.monotonic()
        try:
            result = tool.func(ctx, args)
        except Cancelled:
            ctx.audit(f"Stopped during {name}")
            raise
        except PermissionDenied as exc:
            ctx.audit(f"DENIED inside {name}: {exc}")
            return ToolResult(ok=False, error=str(exc), summary=f"Not permitted: {exc}", verified=False)
        except ToolError as exc:
            result = ToolResult.failure(str(exc))
        except Exception as exc:          # tool bug or library failure: report, don't crash the agent
            log.error("Tool %s crashed:\n%s", name, traceback.format_exc())
            result = ToolResult.failure(f"{type(exc).__name__}: {exc}")
        if result.ok and tool.verify is not None:
            try:
                ok, note = tool.verify(ctx, args, result)
            except Exception as exc:
                ok, note = False, f"verification error: {exc}"
            result.verified, result.verify_note = ok, note
            if not ok:
                result.ok = False
                result.error = f"Verification failed: {note}"
        for p in result.outputs:
            ctx.add_output(p)
        took = time.monotonic() - started
        ctx.audit(f"{'OK' if result.ok else 'FAILED'} {name} in {took:.1f}s: {_short(result.summary or result.error, 200)}")
        return result
