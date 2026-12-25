"""Memory tools: remember facts/preferences and recall them."""
from __future__ import annotations

from .base import Tool, ToolResult

S = "string"


def remember(ctx, a):
    key = (a.get("preference_name") or "").strip()
    if key:
        ctx.db.set_pref(key, a["text"])
        ctx.memory.add("preference", f"{key}: {a['text']}")
        return ToolResult(value=key, summary=f"Saved preference “{key}” = {a['text']}")
    ctx.memory.add("fact", a["text"])
    return ToolResult(value=a["text"], summary=f"Remembered: {a['text']}")


def recall(ctx, a):
    hits = ctx.memory.search(a["query"], k=a.get("limit") or 5, min_score=0.2)
    if not hits:
        return ToolResult(value=[], summary="Nothing relevant in memory.")
    return ToolResult(value=[t for _, _, t in hits],
                      summary="From memory:\n" + "\n".join(f"- {t}" for _, _, t in hits))


TOOLS = [
    Tool("remember", "Store something the user asked WorkMate to remember. Give preference_name for a named "
         "preference (e.g. 'report format'), otherwise it is stored as a general note.",
         {"type": "object", "properties": {"text": {"type": S}, "preference_name": {"type": S}}, "required": ["text"]},
         remember, "memory", status="Saving that to memory..."),
    Tool("recall", "Search WorkMate's memory of earlier tasks, notes and preferences.",
         {"type": "object", "properties": {"query": {"type": S}, "limit": {"type": "integer"}}, "required": ["query"]},
         recall, "memory", status="Checking my memory..."),
]
