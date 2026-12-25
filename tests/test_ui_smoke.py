"""Builds every window and page offscreen and exercises the main flows."""
import pytest
from PySide6.QtCore import QCoreApplication, QElapsedTimer

from workmate.character import MascotRig
from workmate.core.settings import Settings
from workmate.core.states import AgentState
from workmate.engine import OfflineEngine
from workmate.paths import RIG_FILE
from workmate.storage.database import Database


def pump(ms):
    t = QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QCoreApplication.processEvents()


@pytest.fixture
def ctl(qapp, tmp_path):
    from workmate.ui.controller import AppController
    from workmate.ui.theme import STYLESHEET
    qapp.setStyleSheet(STYLESHEET)
    engine = OfflineEngine()
    engine.THINK_MS = 30
    c = AppController(qapp, Settings.load(tmp_path / "s.json"), Database(":memory:"), MascotRig(RIG_FILE), engine)
    yield c
    c.tray.hide()
    c.companion.close()


def test_dashboard_pages_build_and_refresh(ctl):
    ctl.grant_folder(str(ctl.rig.rig_file.parent), read=True, write=False)
    ctl.set_preference("report format", "Word")
    ctl.open_dashboard()
    dash = ctl._dashboard
    for key, page in dash.pages.items():
        dash.show_page(key)
        pump(20)
        assert dash.stack.currentWidget() is page


def test_chat_flow_updates_state_and_history(ctl):
    states = []
    ctl.state_changed.connect(lambda s, _t: states.append(s))
    ctl.toggle_panel()
    ctl.set_composing(True)
    assert ctl.state == AgentState.LISTENING
    ctl.send("help")
    pump(150)
    assert AgentState.THINKING in states
    # back to rest; if the chat box still has focus the robot keeps listening
    assert ctl.state in (AgentState.IDLE, AgentState.LISTENING)
    assert not ctl.engine.busy
    roles = [m.role for m in ctl.db.recent_messages()]
    assert roles == ["user", "assistant"]


def test_stop_and_preview(ctl):
    ctl.preview_state(AgentState.COMPLETED)
    assert ctl.state == AgentState.COMPLETED
    ctl.stop("test")
    assert ctl.state == AgentState.IDLE
    assert any("Stop requested" in a.text for a in ctl.db.recent_activity(10, "security"))


@pytest.fixture
def ai_ctl(qapp, tmp_path):
    import sys
    from pathlib import Path

    from fake_llm import FakeLLM
    from test_agent_pipeline import mvp_plan
    from workmate.engine.ai_engine import AIEngine
    from workmate.ui.controller import AppController
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from make_samples import make_samples
    folder = tmp_path / "Downloads"
    make_samples(folder)
    out = tmp_path / "out"
    db = Database(":memory:")
    engine = AIEngine(db, llm=FakeLLM(plan=mvp_plan(folder, out)), output_folder=lambda: out)
    c = AppController(qapp, Settings.load(tmp_path / "s.json"), db, MascotRig(RIG_FILE), engine)
    c.out = out
    yield c
    c.shutdown()
    c.companion.close()


def test_ai_task_with_approval_popups(ai_ctl):
    ctl = ai_ctl
    done = []
    states = []
    ctl.task_finished.connect(done.append)
    ctl.state_changed.connect(lambda s, _t: states.append(s))
    ctl.open_dashboard("tasks")
    ctl.send("Compare the quotations in Downloads")
    t = QElapsedTimer()
    t.start()
    clicked = 0
    while not done and t.elapsed() < 30000:
        QCoreApplication.processEvents()
        for rid, popup in list(ctl._popups.items()):
            popup.buttons["once"].click()            # the user presses "Approve" next to the robot
            clicked += 1
    assert done and done[0]["status"] == "completed"
    assert clicked >= 2                              # read the folder + write the reports
    assert AgentState.WAITING_APPROVAL in states and AgentState.COMPLETED in states
    assert len(ctl.plan["outputs"]) == 2 and all(s["status"] == "done" for s in ctl.plan["steps"])
    dash = ctl._dashboard
    for key in dash.pages:
        dash.show_page(key)
        pump(10)
    assert any(a.category == "audit" for a in ctl.db.recent_activity(200))


def test_settings_apply(ctl):
    ctl.update_setting("character_size", "small")
    small = ctl.companion.width()
    ctl.update_setting("character_size", "large")
    assert ctl.companion.width() > small
    ctl.update_setting("fps", 30)
    ctl.update_setting("show_bubble", False)
    assert ctl.companion.show_bubble is False


def test_single_click_listens_double_click_opens_chat(ctl, monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    calls = []
    monkeypatch.setattr(ctl, "set_voice", lambda on: calls.append(("voice", on)))
    c = ctl.companion
    c.show()
    pump(100)
    centre = QPoint(c.width() // 2, c.height() // 2)
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=centre)
    pump(600)
    assert calls == [("voice", True)] and not (ctl._panel is not None and ctl._panel.isVisible())
    calls.clear()
    QTest.mouseDClick(c, Qt.MouseButton.LeftButton, pos=centre)
    pump(600)
    assert ctl.panel.isVisible() and ("voice", True) not in calls
