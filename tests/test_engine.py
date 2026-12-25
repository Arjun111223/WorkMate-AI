from PySide6.QtCore import QCoreApplication, QElapsedTimer

from workmate.core import events as ev
from workmate.core.states import AgentState
from workmate.engine.offline import HELP_TEXT, UNSUPPORTED_TEXT, OfflineEngine, reply_for


def pump(ms):
    t = QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QCoreApplication.processEvents()


def test_reply_rules():
    assert reply_for("help") == HELP_TEXT
    assert "Status" in reply_for("what's your status?")
    assert reply_for("Hello there").startswith("Hello")
    # anything it cannot do is refused honestly, never faked
    assert reply_for("Summarise the PDFs in Downloads") == UNSUPPORTED_TEXT


def test_submit_reports_thinking_then_reply(qapp):
    eng = OfflineEngine()
    eng.THINK_MS = 50
    got = []
    eng.event.connect(got.append)
    eng.submit("hello")
    assert eng.state == AgentState.THINKING
    pump(200)
    kinds = [(e.kind, e.state) for e in got]
    assert (ev.STATE, AgentState.THINKING) in kinds
    assert any(e.kind == ev.MESSAGE for e in got)
    assert got[-1].kind == ev.STATE and got[-1].state == AgentState.IDLE


def test_stop_cancels_pending_reply(qapp):
    eng = OfflineEngine()
    eng.THINK_MS = 80
    got = []
    eng.event.connect(got.append)
    eng.submit("compare my quotations")
    eng.stop("test")
    pump(200)
    assert not any(e.kind == ev.MESSAGE for e in got)
    assert eng.state == AgentState.IDLE
    assert any(e.kind == ev.ACTIVITY and e.data["category"] == "security" for e in got)


def test_pause_and_resume(qapp):
    eng = OfflineEngine()
    eng.THINK_MS = 60
    got = []
    eng.event.connect(got.append)
    eng.submit("help")
    eng.pause()
    assert eng.state == AgentState.PAUSED
    pump(150)
    assert not any(e.kind == ev.MESSAGE for e in got)
    eng.resume()
    pump(250)
    assert any(e.kind == ev.MESSAGE for e in got)
    assert eng.state == AgentState.IDLE
