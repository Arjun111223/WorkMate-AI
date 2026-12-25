from dataclasses import fields

from workmate.character.animator import Animator, Pose
from workmate.core.states import AgentState

SCALAR = [f.name for f in fields(Pose) if f.name not in ("t", "state", "tail", "indicators")]


def run(anim, seconds, fps=50):
    pose = None
    for _ in range(int(seconds * fps)):
        pose = anim.update(1 / fps)
    return pose


def test_every_state_shows_its_indicator():
    expected = {
        AgentState.LISTENING: "listening", AgentState.THINKING: "thinking", AgentState.PLANNING: "planning",
        AgentState.WORKING: "working", AgentState.WAITING_APPROVAL: "approval",
        AgentState.COMPLETED: "completed", AgentState.ERROR: "error", AgentState.PAUSED: "paused",
    }
    for state, ind in expected.items():
        a = Animator(seed=1)
        a.set_state(state)
        pose = run(a, 2.0)
        assert pose.indicators.get(ind, 0) > 0.95, state
        others = [k for k, v in pose.indicators.items() if k != ind and v > 0.05]
        assert not others, (state, others)


def test_transitions_are_smooth():
    """No parameter may jump between consecutive frames when the state changes."""
    a = Animator(seed=3)
    prev = run(a, 1.0)
    # generous per-frame limits (artwork px or degrees at 50 fps)
    limits = {"body_y": 6.0, "arm_l": 4.0, "arm_r": 4.0, "hand_l": 7.0, "hand_r": 7.0, "head_tilt": 2.0}
    for state in list(AgentState) + [AgentState.IDLE]:
        a.set_state(state)
        for _ in range(100):
            pose = a.update(1 / 50)
            for name, lim in limits.items():
                assert abs(getattr(pose, name) - getattr(prev, name)) <= lim, (state, name)
            prev = pose


def test_blinks_happen_naturally():
    a = Animator(seed=5)
    closed = 0
    for _ in range(50 * 12):
        if a.update(1 / 50).eye_open < 0.3:
            closed += 1
    assert closed >= 2           # at least one blink in 12 s
    assert closed < 50 * 12 * 0.1  # but eyes are mostly open


def test_completed_raises_arms_and_returns():
    a = Animator(seed=2)
    rest = run(a, 1.0)
    a.set_state(AgentState.COMPLETED)
    up = run(a, 2.0)
    assert up.arm_l > rest.arm_l + 15 and up.arm_r > rest.arm_r + 15
    a.set_state(AgentState.IDLE)
    back = run(a, 3.0)
    assert abs(back.arm_l) < 6 and abs(back.arm_r) < 6


def test_pose_values_stay_bounded():
    a = Animator(seed=9)
    for state in AgentState:
        a.set_state(state)
        for _ in range(150):
            p = a.update(1 / 50)
            assert -60 <= p.body_y <= 30
            assert -1.0 <= p.look_x <= 1.0 and -1.0 <= p.look_y <= 1.0
            assert 0.0 < p.eye_open <= 1.0
            assert -20 <= p.head_tilt <= 25
            assert -30 <= p.arm_l <= 60 and -30 <= p.arm_r <= 60


def test_pointer_tracking_when_listening():
    a = Animator(seed=4)
    a.set_state(AgentState.LISTENING)
    a.set_pointer(-1.0, 0.0, near=True)
    p = run(a, 1.0)
    assert p.look_x < -0.5
