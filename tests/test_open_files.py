"""Opening files: single path, list from a search, first-item references, and safety limits."""
import os

import pytest

from test_agent_safety import make_ctx
from workmate.agent.control import DENY


@pytest.fixture
def pdfs(tmp_path):
    d = tmp_path / "Desktop"
    d.mkdir()
    for n in ("a.pdf", "b.pdf", "c.pdf", "d.pdf", "e.pdf"):
        (d / n).write_bytes(b"%PDF-1.4")
    return d


@pytest.fixture
def opened(monkeypatch):
    seen = []
    monkeypatch.setattr(os, "startfile", lambda p: seen.append(os.path.basename(p)), raising=False)
    return seen


def test_open_single_path_and_one_item_list(pdfs, opened, tmp_path):
    ctx, run, _ = make_ctx(tmp_path)
    assert run.run("open_path", {"path": str(pdfs / "a.pdf")}).ok
    assert run.run("open_path", {"path": [str(pdfs / "b.pdf")]}).ok       # what the planner sent before the fix
    assert opened == ["a.pdf", "b.pdf"]


def test_open_many_asks_first(pdfs, opened, tmp_path):
    ctx, run, asked = make_ctx(tmp_path, decision=DENY)
    ctx.db.set_folder_permission(str(pdfs), True, False)
    r = run.run("open_path", {"path": [str(p) for p in sorted(pdfs.iterdir())]})
    assert not r.ok and asked and "Open 5 files" in asked[0].detail and opened == []


def test_open_refuses_programs(tmp_path, opened):
    exe = tmp_path / "x.exe"
    exe.write_bytes(b"MZ")
    ctx, run, _ = make_ctx(tmp_path)
    assert not run.run("open_path", {"path": str(exe)}).ok and opened == []


def test_other_path_tools_explain_lists(pdfs, tmp_path):
    ctx, run, _ = make_ctx(tmp_path)
    r = run.run("read_document", {"path": [str(pdfs / "a.pdf"), str(pdfs / "b.pdf")]})
    assert not r.ok and "ONE path" in r.error


def test_find_matches_names_loosely(tmp_path):
    d = tmp_path / "Desktop"
    d.mkdir()
    for n in ("FDS.plag.pdf", "EVS-Field Visit Report 12.pdf", "other.pdf"):
        (d / n).write_bytes(b"%PDF")
    ctx, run, _ = make_ctx(tmp_path)
    for query, expected in (("fds plag", "FDS.plag.pdf"), ("evs field visit", "EVS-Field Visit Report 12.pdf"),
                            ("FDS.plag", "FDS.plag.pdf")):
        r = run.run("find_files", {"folder": str(d), "name_contains": [query]})
        assert [os.path.basename(x) for x in r.value] == [expected], query


def test_first_item_reference(tmp_path):
    from workmate.agent.graph import AgentGraph
    from workmate.agent.tools import build_registry
    ctx, _, _ = make_ctx(tmp_path)
    g = AgentGraph(build_registry(), ctx)
    res = {"s1": ["x.pdf", "y.pdf"], "s2": {"path": "z"}}
    assert g._resolve("@s1[0]", res) == "x.pdf"
    assert g._resolve("@s1[-1]", res) == "y.pdf"
    assert g._resolve({"path": "@s1"}, res) == {"path": ["x.pdf", "y.pdf"]}
    assert g._resolve("@s2.path", res) == "z"
