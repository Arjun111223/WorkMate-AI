"""The agent workflow as a LangGraph state graph.

OBSERVE -> UNDERSTAND -> PLAN -> CHECK PERMISSIONS -> EXECUTE -> VERIFY -> (next step | retry)
        -> FINAL VERIFY -> REPORT
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from workmate.core import events as ev
from workmate.core.events import AgentEvent
from workmate.core.states import AgentState as S
from workmate.llm import LLMError

from .context import ToolContext
from .control import Cancelled
from .prompts import PLANNER_RETRY, REPORT_SYSTEM, now_line, planner_system, repair_system, step_system, untrusted
from .tools.base import PermissionDenied, ToolError, ToolRegistry, ToolResult, ToolRunner, validate_args

log = logging.getLogger(__name__)
REF = re.compile(r"^@(s\d+)(?:\[(-?\d+)\])?(?:\.([\w ]+))?$")
MAX_DYNAMIC_CALLS = 8


class GraphState(TypedDict, total=False):
    request: str
    history: list[dict]
    observation: str
    mode: str
    understanding: str
    reply: str
    steps: list[dict]
    current: int
    results: dict[str, Any]
    verified_outputs: list[str]
    missing_outputs: list[str]
    status: str
    report: str
    next: str


class AgentGraph:
    def __init__(self, registry: ToolRegistry, ctx: ToolContext):
        self.registry = registry
        self.ctx = ctx
        self.runner = ToolRunner(registry, ctx)
        g = StateGraph(GraphState)
        for name in ("observe", "understand", "plan", "check_permissions", "execute", "verify", "final_verify",
                     "report"):
            g.add_node(name, getattr(self, name))
        g.add_edge(START, "observe")
        g.add_edge("observe", "understand")
        g.add_conditional_edges("understand", lambda s: "plan" if s.get("mode") == "task" else "report",
                                {"plan": "plan", "report": "report"})
        g.add_conditional_edges("plan", lambda s: "check_permissions" if s.get("steps") else "report",
                                {"check_permissions": "check_permissions", "report": "report"})
        g.add_edge("check_permissions", "execute")
        g.add_edge("execute", "verify")
        g.add_conditional_edges("verify", lambda s: s["next"],
                                {"check_permissions": "check_permissions", "final_verify": "final_verify"})
        g.add_edge("final_verify", "report")
        g.add_edge("report", END)
        self.app = g.compile()

    # ------------------------------------------------------------- helpers
    def emit(self, e: AgentEvent) -> None:
        self.ctx.emit(e)

    def state(self, st: S, text: str) -> None:
        self.emit(AgentEvent.state_change(st, text))

    def step_event(self, index: int, status: str, detail: str = "") -> None:
        self.emit(AgentEvent(ev.STEP, data={"task_id": self.ctx.task_id, "index": index, "status": status,
                                            "detail": detail[:300]}))

    def _cancel(self) -> bool:
        return self.ctx.control.cancelled

    def run(self, request: str, history: list[dict]) -> GraphState:
        return self.app.invoke({"request": request, "history": history, "results": {}, "current": 0},
                               config={"recursion_limit": 300})

    # --------------------------------------------------------------- nodes
    def observe(self, s: GraphState) -> dict:
        self.ctx.control.checkpoint()
        self.state(S.THINKING, "Understanding your request...")
        mem = ""
        try:
            mem = self.ctx.memory.context(s["request"])
        except Exception as exc:
            log.warning("memory lookup failed: %s", exc)
        obs = "\n".join(x for x in (now_line(), f"Output folder: {self.ctx.output_folder}",
                                    "Permissions:\n" + self.ctx.permissions.summary(), mem) if x)
        return {"observation": obs}

    def understand(self, s: GraphState) -> dict:
        self.ctx.control.checkpoint()
        msgs = [{"role": "system", "content": planner_system(self.registry.catalog(), str(self.ctx.output_folder))}]
        for h in (s.get("history") or [])[-8:]:
            msgs.append({"role": "assistant" if h["role"] == "assistant" else "user",
                         "content": str(h.get("content") or h.get("text") or "")[:2000]})
        msgs.append({"role": "user", "content": f"[Context]\n{s.get('observation', '')}\n\n[Request]\n{s['request']}"})
        data = None
        for attempt in range(2):
            try:
                data = self.ctx.llm.chat_json(msgs, cancel=self._cancel)
            except Cancelled:
                raise
            except LLMError as exc:
                if "valid JSON" not in str(exc) or attempt:
                    raise
                data = None
            log.info("Planner reply: %s", json.dumps(data, ensure_ascii=False, default=str)[:3000])
            if _valid_plan(data):
                break
            msgs = msgs + [{"role": "assistant", "content": json.dumps(data, default=str)[:2000]},
                           {"role": "user", "content": PLANNER_RETRY}]
            data = None
        if data is None:
            return {"mode": "chat", "understanding": "", "steps": [],
                    "reply": "Sorry — I couldn't turn that into a plan. Could you rephrase it, e.g. "
                             "“compare the quotation PDFs in Downloads and make an Excel table”?"}
        mode = data["mode"]
        steps = [st for st in (data.get("steps") or []) if isinstance(st, dict)]
        if mode == "task" and not steps:
            mode = "chat"
        reply = str(data.get("reply") or "")
        if _looks_like_code(reply):
            reply = ""
        return {"mode": mode, "understanding": str(data.get("understanding") or ""),
                "reply": reply, "steps": steps if mode == "task" else []}

    def plan(self, s: GraphState) -> dict:
        self.ctx.control.checkpoint()
        clean, seen = [], set()
        for i, st in enumerate(s.get("steps") or []):
            if not isinstance(st, dict):
                continue
            sid = str(st.get("id") or f"s{i + 1}")
            if sid in seen:
                sid = f"s{i + 1}"
            seen.add(sid)
            tool = st.get("tool")
            if tool and self.registry.get(tool) is None:
                log.warning("Planner used unknown tool %s; step becomes dynamic", tool)
                tool = None
            args = st.get("args") if isinstance(st.get("args"), dict) else None
            clean.append({"id": sid, "description": str(st.get("description") or tool or "Step"),
                          "tool": tool, "args": args, "status": "pending", "attempts": 0, "summary": "",
                          "error": ""})
        clean = clean[:15]
        self.state(S.PLANNING, "Planning the steps...")
        self.emit(AgentEvent(ev.PLAN, data={"task_id": self.ctx.task_id, "goal": s.get("understanding", ""),
                                            "steps": [{"id": c["id"], "description": c["description"],
                                                       "tool": c["tool"]} for c in clean]}))
        self.ctx.db.update_task(self.ctx.task_id, goal=s.get("understanding", ""),
                                plan=[{"id": c["id"], "description": c["description"], "tool": c["tool"]}
                                      for c in clean])
        if s.get("reply"):
            self.emit(AgentEvent.message(s["reply"]))
        self.ctx.control.sleep(0.8)      # let the planning animation read
        return {"steps": clean, "current": 0}

    def _resolve(self, value, results: dict):
        if isinstance(value, str):
            m = REF.match(value.strip())
            if m:
                sid, index, field = m.group(1), m.group(2), m.group(3)
                if sid not in results:
                    raise ToolError(f"this step needs the result of step {sid}, which did not succeed")
                v = results[sid]
                if index is not None:
                    if not isinstance(v, list) or not v:
                        raise ToolError(f"step {sid} found nothing, so there is no item to use")
                    try:
                        v = v[int(index)]
                    except IndexError:
                        raise ToolError(f"step {sid} returned only {len(v)} item(s)")
                if field and isinstance(v, dict):
                    v = v.get(field)
                return v
            return value
        if isinstance(value, list):
            out = [self._resolve(v, results) for v in value]
            # ["@s1"] where s1 produced a list -> that list itself
            if len(value) == 1 and isinstance(value[0], str) and REF.match(value[0].strip()) and isinstance(out[0], list):
                return out[0]
            return out
        if isinstance(value, dict):
            return {k: self._resolve(v, results) for k, v in value.items()}
        return value

    def check_permissions(self, s: GraphState) -> dict:
        self.ctx.control.checkpoint()
        steps = s["steps"]
        i = s["current"]
        step = steps[i]
        step["status"] = "running"
        step["authorized"] = False
        step["resolved"] = None
        self.step_event(i, "running", step["description"])
        if not step["tool"] or step["args"] is None:
            return {"steps": steps}            # dynamic step: each call is checked as it happens
        tool = self.registry.get(step["tool"])
        self.state(S.WORKING, "Checking permissions...")
        try:
            resolved = self._resolve(step["args"], s.get("results") or {})
            resolved = validate_args(tool, resolved)
            self.ctx.permissions.authorize(tool, resolved, self.ctx)
            step["resolved"] = resolved
            step["authorized"] = True
        except PermissionDenied as exc:
            step["status"], step["error"] = "denied", str(exc)
            self.ctx.audit(f"DENIED {tool.name}: {exc}")
        except ToolError as exc:
            step["status"], step["error"] = "failed", str(exc)
        return {"steps": steps}

    def execute(self, s: GraphState) -> dict:
        self.ctx.control.checkpoint()
        steps = s["steps"]
        i = s["current"]
        step = steps[i]
        results = dict(s.get("results") or {})
        if step["status"] in ("denied", "failed"):
            return {"steps": steps}
        tool = self.registry.get(step["tool"]) if step["tool"] else None
        self.state(S.WORKING, (tool.status if tool and tool.status else step["description"]))
        if step["authorized"]:
            res = self.runner.run(step["tool"], step["resolved"], preauthorized=True)
        else:
            res = self._dynamic(s, step)
        step["result"] = res
        if res.ok:
            results[step["id"]] = res.value
        return {"steps": steps, "results": results}

    def _context_lines(self, s: GraphState) -> str:
        lines = []
        for st in s["steps"]:
            if st.get("status") in ("done", "failed", "denied") or st.get("summary"):
                lines.append(f"{st['id']} [{st['status']}] {st['description']}: "
                             f"{(st.get('summary') or st.get('error') or '')[:1500]}")
        return "\n".join(lines)

    def _dynamic(self, s: GraphState, step: dict) -> ToolResult:
        suggested = self.registry.get(step["tool"]) if step["tool"] else None
        names = None
        if suggested is not None and suggested.category in ("browser", "desktop", "screen"):
            names = [t.name for t in self.registry.all()
                     if t.category in ("browser", "desktop", "screen") or t.name in ("wait",)]
        tools = self.registry.schemas(names)
        msgs = [{"role": "system", "content": step_system()},
                {"role": "user", "content": f"Overall goal: {s.get('understanding') or s['request']}\n"
                 f"User request: {s['request']}\nCurrent step: {step['description']}"
                 + (f"\nSuggested tool: {step['tool']}" if step["tool"] else "")
                 + f"\nOutput folder: {self.ctx.output_folder}\n\nResults of earlier steps:\n"
                 + untrusted(self._context_lines(s) or "none", "earlier results", 12000)}]
        last: ToolResult | None = None
        any_ok = False
        for _ in range(MAX_DYNAMIC_CALLS):
            self.ctx.control.checkpoint()
            msg = self.ctx.llm.chat(msgs, tools=tools, cancel=self._cancel)
            calls = msg.get("tool_calls") or []
            if not calls:
                note = (msg.get("content") or "").strip()
                if last is None:
                    return ToolResult(value=note, summary=note or "Nothing to do for this step.", ok=bool(note))
                last.summary = (last.summary + ("\n" + note if note else "")).strip()
                return last
            msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for call in calls:
                fn = call.get("function", {})
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                if isinstance(args, dict):
                    args = self._resolve(args, s.get("results") or {})
                tool = self.registry.get(fn.get("name", ""))
                if tool and tool.status:
                    self.state(S.WORKING, tool.status)
                last = self.runner.run(fn.get("name", ""), args)
                any_ok = any_ok or last.ok
                content = last.summary if last.ok else f"ERROR: {last.error}"
                msgs.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": untrusted(content, f"result of {fn.get('name')}", 8000)})
                if not last.ok and ("declined" in last.error or "Not permitted" in last.summary):
                    return last          # the user said no: don't try to work around it
        if last is None:
            return ToolResult.failure("no action was taken")
        if not any_ok:
            last.ok = False
        return last

    def verify(self, s: GraphState) -> dict:
        steps = s["steps"]
        i = s["current"]
        step = steps[i]
        res: ToolResult | None = step.get("result")
        if step["status"] not in ("denied", "failed") and res is not None:
            if res.ok:
                step["status"] = "done"
                step["summary"] = res.summary
                note = res.verify_note or ""
                self.step_event(i, "done", note or res.summary.split("\n")[0])
            else:
                step["error"] = res.error or "failed"
                step["summary"] = res.summary
                if step["authorized"] and step["attempts"] < 1 and "declined" not in step["error"] \
                        and "Not permitted" not in (res.summary or "") and not self._cancel():
                    fix = self._repair(step)
                    if fix is not None:
                        step["attempts"] += 1
                        step["args"] = fix
                        step["status"] = "pending"
                        self.step_event(i, "retrying", step["error"])
                        self.state(S.WORKING, "Fixing a problem and retrying...")
                        return {"steps": steps, "next": "check_permissions"}
                step["status"] = "failed"
        if step["status"] in ("denied", "failed"):
            self.step_event(i, step["status"], step["error"])
        nxt = i + 1
        if nxt < len(steps):
            return {"steps": steps, "current": nxt, "next": "check_permissions"}
        return {"steps": steps, "next": "final_verify"}

    def _repair(self, step: dict) -> dict | None:
        tool = self.registry.get(step["tool"])
        try:
            data = self.ctx.llm.chat_json([
                {"role": "system", "content": repair_system()},
                {"role": "user", "content": f"Tool: {tool.brief()}\nArguments used: "
                 f"{json.dumps(step['args'], default=str)[:3000]}\nError: {step['error']}"}], cancel=self._cancel)
        except Cancelled:
            raise
        except Exception:
            return None
        if isinstance(data, dict) and data.get("retry") and isinstance(data.get("args"), dict):
            return data["args"]
        return None

    def final_verify(self, s: GraphState) -> dict:
        self.ctx.control.checkpoint()
        self.state(S.WORKING, "Verifying the results...")
        verified, missing = [], []
        for p in self.ctx.outputs:
            path = Path(p)
            if path.exists() and (path.is_dir() or path.stat().st_size > 0):
                verified.append(p)
            else:
                missing.append(p)
        steps = s["steps"]
        done = [x for x in steps if x["status"] == "done"]
        bad = [x for x in steps if x["status"] in ("failed", "denied")]
        if not bad and not missing:
            status = "completed"
        elif done:
            status = "partial"
        else:
            status = "denied" if all(x["status"] == "denied" for x in bad) else "failed"
        return {"verified_outputs": verified, "missing_outputs": missing, "status": status}

    def report(self, s: GraphState) -> dict:
        self.ctx.control.checkpoint()
        if s.get("mode") in ("chat", "clarify") or not s.get("steps"):
            text = s.get("reply") or "Sorry, I couldn't work out what to do. Could you rephrase that?"
            return {"report": text, "status": "chat"}
        steps = s["steps"]
        record = "\n".join(f"{x['id']} {x['description']}: {x['status']}"
                           + (f" — {x['error']}" if x.get("error") and x["status"] != "done" else "")
                           + (f" — {x['summary'][:600]}" if x["status"] == "done" else "") for x in steps)
        files = s.get("verified_outputs") or []
        record += "\nVerified output files: " + (", ".join(files) if files else "none")
        if s.get("missing_outputs"):
            record += "\nOutput files that could NOT be verified: " + ", ".join(s["missing_outputs"])
        record += f"\nOverall status: {s.get('status')}"
        try:
            text = self.ctx.llm.text([{"role": "system", "content": REPORT_SYSTEM},
                                      {"role": "user", "content": f"User request: {s['request']}\n\n"
                                       + untrusted(record, "execution record", 12000)}], cancel=self._cancel)
        except Cancelled:
            raise
        except Exception as exc:
            log.warning("report generation failed: %s", exc)
            text = ""
        if not text:
            done = sum(1 for x in steps if x["status"] == "done")
            text = f"I finished {done} of {len(steps)} steps."
            fails = [f"{x['description']}: {x['error']}" for x in steps if x["status"] in ("failed", "denied")]
            if fails:
                text += " Problems: " + "; ".join(fails)
        if files:
            text += "\n\nFiles:\n" + "\n".join(f"• {f}" for f in files)
        return {"report": text}


def _valid_plan(data) -> bool:
    if not isinstance(data, dict) or data.get("mode") not in ("chat", "task", "clarify"):
        return False
    if data["mode"] == "task":
        steps = data.get("steps")
        return isinstance(steps, list) and bool(steps) and all(isinstance(x, dict) for x in steps)
    return bool(str(data.get("reply") or "").strip()) and not _looks_like_code(str(data.get("reply")))


def _looks_like_code(text: str) -> bool:
    """A reply that is really raw JSON / a tool call must never be shown to the user as an answer."""
    t = text.strip()
    return t.startswith(("[{", "{\"", "{'", "[{'")) or "'parameters':" in t or '"parameters":' in t


def summarize_status(status: str) -> tuple[S, str]:
    return {
        "completed": (S.COMPLETED, "Task completed!"),
        "partial": (S.ERROR, "Finished, but some steps had problems."),
        "failed": (S.ERROR, "I couldn't complete this task."),
        "denied": (S.IDLE, "Okay, I didn't do it."),
    }.get(status, (S.IDLE, ""))


def elapsed(start: float) -> str:
    return f"{time.monotonic() - start:.1f}s"
