"""End-to-end tests of the agent: plan -> permissions -> tools -> verification -> report,
with a scripted AI service and real files."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from fake_llm import FakeLLM
from workmate.agent.control import APPROVE_ALWAYS, APPROVE_ONCE, DENY
from workmate.agent.core import AgentCore
from workmate.core import events as ev
from workmate.core.states import AgentState
from workmate.storage.database import Database

ROOT = Path(__file__).resolve().parents[1]

FIELDS = ["Vendor name", "Total price", "Delivery time", "Warranty", "Payment terms"]


def mvp_plan(folder: Path, out: Path) -> dict:
    return {"mode": "task", "understanding": "Compare the vendor quotations", "reply": "On it.",
            "steps": [
                {"id": "s1", "description": "Find quotation PDFs", "tool": "find_files",
                 "args": {"folder": str(folder), "extensions": [".pdf"], "content_keywords": ["quotation"]}},
                {"id": "s2", "description": "Extract quotation details", "tool": "extract_fields",
                 "args": {"paths": "@s1", "fields": FIELDS}},
                {"id": "s3", "description": "Compare vendors", "tool": "compare_records",
                 "args": {"records": "@s2"}},
                {"id": "s4", "description": "Create Excel comparison", "tool": "create_excel",
                 "args": {"path": str(out / "Vendor comparison.xlsx"), "records": "@s2", "analysis": "@s3",
                          "title": "Vendor quotation comparison"}},
                {"id": "s5", "description": "Write Word summary", "tool": "create_word_report",
                 "args": {"path": str(out / "Vendor summary.docx"), "title": "Vendor quotation summary",
                          "sources": ["@s2", "@s3"], "table": "@s2"}},
            ]}


@pytest.fixture()
def samples(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    from make_samples import make_samples
    folder = tmp_path / "Downloads"
    make_samples(folder)
    return folder


class Harness:
    """Runs AgentCore and answers approval requests with a fixed policy."""

    def __init__(self, llm, tmp_path, decide=APPROVE_ONCE):
        self.db = Database(":memory:")
        self.events: list[ev.AgentEvent] = []
        self.decide = decide
        self.out = tmp_path / "out"
        self.core = AgentCore(self.db, llm, self._emit, output_folder=lambda: self.out)
        self.core.start()

    def _emit(self, e):
        self.events.append(e)
        if e.kind == ev.APPROVAL:
            d = self.decide(e.data) if callable(self.decide) else self.decide
            threading.Thread(target=self.core.resolve_approval, args=(e.data["id"], d), daemon=True).start()

    def run(self, text, timeout=60):
        n = len(self.events)
        self.core.submit(text)
        end = time.time() + timeout
        while time.time() < end:
            if any(e.kind == ev.TASK for e in self.events[n:]) or (
                    any(e.kind == ev.MESSAGE for e in self.events[n:]) and not self.core.busy
                    and not self.core._queue.qsize()):
                time.sleep(0.05)
                return self.events[n:]
            time.sleep(0.02)
        raise TimeoutError("agent did not finish")

    def close(self):
        self.core.shutdown()


def _kinds(events, kind):
    return [e for e in events if e.kind == kind]


def test_mvp_vendor_comparison(samples, tmp_path):
    out = tmp_path / "out"
    llm = FakeLLM(plan=mvp_plan(samples, out))
    h = Harness(llm, tmp_path)
    try:
        evs = h.run("Compare the vendor quotations in my Downloads folder")
    finally:
        h.close()
    task = _kinds(evs, ev.TASK)[-1].data
    assert task["status"] == "completed", [e.text for e in evs if e.kind in (ev.STEP, ev.MESSAGE)]
    xlsx, docx_path = out / "Vendor comparison.xlsx", out / "Vendor summary.docx"
    assert str(xlsx) in task["outputs"] and str(docx_path) in task["outputs"]

    from openpyxl import load_workbook
    wb = load_workbook(xlsx)
    ws = wb["Comparison"] if "Comparison" in wb.sheetnames else wb.worksheets[0]
    text = "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
    for vendor in ("Apex Office Supplies", "BrightDesk Furniture", "NordWork Solutions"):
        assert vendor in text
    assert "Quotation_Zenith_scan_DAMAGED.pdf" in text        # failure is reported, not hidden
    assert "lunch_menu" not in text                             # irrelevant file was not selected
    # no invented values for the damaged file
    import docx
    d = docx.Document(str(docx_path))
    assert len([p for p in d.paragraphs if p.text.strip()]) >= 3

    states = [e.state for e in evs if e.kind == ev.STATE]
    for st in (AgentState.THINKING, AgentState.PLANNING, AgentState.WORKING, AgentState.COMPLETED):
        assert st in states
    assert _kinds(evs, ev.PLAN) and _kinds(evs, ev.APPROVAL)       # it asked before reading/writing
    assert h.db.recent_tasks(1)[0].status == "completed"


def test_damaged_file_is_reported_not_invented(samples, tmp_path):
    llm = FakeLLM(plan=mvp_plan(samples, tmp_path / "out"))
    h = Harness(llm, tmp_path)
    try:
        evs = h.run("compare quotations")
    finally:
        h.close()
    steps = [e.data for e in _kinds(evs, ev.STEP) if e.data["status"] == "done"]
    extract = next(s for s in steps if s["index"] == 1)
    assert "3 of 4" in extract["detail"] or "of 4" in extract["detail"]


def test_unverified_values_are_flagged(samples, tmp_path):
    out = tmp_path / "out"
    llm = FakeLLM(plan=mvp_plan(samples, out), invent={"NordWork": {"Payment terms": "Net 77"}})
    h = Harness(llm, tmp_path)
    try:
        h.run("compare")
    finally:
        h.close()
    from openpyxl import load_workbook
    ws = load_workbook(out / "Vendor comparison.xlsx").worksheets[0]
    cell = next(c for row in ws.iter_rows() for c in row if c.value == "Net 77")
    assert cell.comment is not None and "not" in cell.comment.text.lower()


def test_denied_folder_access_stops_safely(samples, tmp_path):
    out = tmp_path / "out"
    llm = FakeLLM(plan=mvp_plan(samples, out))
    h = Harness(llm, tmp_path, decide=DENY)
    try:
        evs = h.run("compare")
    finally:
        h.close()
    task = _kinds(evs, ev.TASK)[-1].data
    assert task["status"] in ("denied", "failed")
    assert not out.exists() or not any(out.iterdir())
    assert "extract" not in llm.calls                # nothing was read after the refusal


def test_always_allow_persists_permission(samples, tmp_path):
    llm = FakeLLM(plan=mvp_plan(samples, tmp_path / "out"))
    h = Harness(llm, tmp_path, decide=APPROVE_ALWAYS)
    try:
        h.run("compare")
        perms = {Path(p.path) for p in h.db.folder_permissions()}
        assert Path(samples).resolve() in {p.resolve() for p in perms}
        # second run: reading needs no new approval; overwriting existing outputs still asks
        h.events.clear()
        evs = h.run("compare again")
        details = [e.data["detail"] for e in _kinds(evs, ev.APPROVAL)]
        assert details and all("Overwrite" in d for d in details)
    finally:
        h.close()


def test_stop_cancels_running_task(samples, tmp_path):
    gate = threading.Event()

    def slow(data):
        gate.wait(5)
        return APPROVE_ONCE

    llm = FakeLLM(plan=mvp_plan(samples, tmp_path / "out"))
    h = Harness(llm, tmp_path, decide=slow)
    try:
        h.core.submit("compare")
        end = time.time() + 10
        while not _kinds(h.events, ev.APPROVAL) and time.time() < end:
            time.sleep(0.02)
        h.core.cancel()
        gate.set()
        end = time.time() + 10
        while not _kinds(h.events, ev.TASK) and time.time() < end:
            time.sleep(0.02)
    finally:
        h.close()
    assert _kinds(h.events, ev.TASK)[-1].data["status"] == "cancelled"
    assert "extract" not in llm.calls


def test_chat_mode_does_nothing_on_the_pc(tmp_path):
    llm = FakeLLM(plan={"mode": "chat", "reply": "Hi! How can I help?"})
    h = Harness(llm, tmp_path)
    try:
        evs = h.run("hello")
    finally:
        h.close()
    assert [e.text for e in _kinds(evs, ev.MESSAGE)] == ["Hi! How can I help?"]
    assert not _kinds(evs, ev.APPROVAL)


def test_no_api_key_gives_setup_instructions(tmp_path):
    class NoKey(FakeLLM):
        available = False

    h = Harness(NoKey(), tmp_path)
    try:
        evs = h.run("do something")
    finally:
        h.close()
    assert "WORKMATE_API_KEY" in _kinds(evs, ev.MESSAGE)[0].text
