"""Procedural skeletal animation for the cut-out mascot.

The animator is pure Python (no Qt) so it can be unit tested.  Every animation
state is a set of *target* parameters; the current parameters ease towards the
targets with exponential smoothing, so switching state never produces a jump.
Oscillations are driven by phase accumulators, which means changing a speed
does not cause a phase discontinuity either.

Units: angles in degrees, distances in artwork pixels (original image scale).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from workmate.core.states import AgentState

TAU = math.tau

# Idle values; every state starts from these and overrides some of them.
BASE: dict[str, float] = {
    "float_amp": 12.0, "float_speed": 0.42, "hop": 0.0,
    "breath": 0.010, "breath_speed": 0.27,
    "lean": 0.0, "lean_amp": 1.1, "lean_speed": 0.21,
    "head_tilt": 0.0, "head_amp": 2.4, "head_speed": 0.29,
    "arm_l": 0.0, "arm_r": 0.0, "arm_amp": 2.6, "arm_speed": 0.33,
    "hand_l": 0.0, "hand_r": 0.0, "hand_amp": 3.0,
    "typing": 0.0, "gesture": 0.0, "wave": 0.0,
    "tail_amp": 1.5, "tail_speed": 0.5,
    "glow": 0.45, "glow_pulse": 0.35, "glow_speed": 0.55,
    "eye_open": 1.0, "eye_scale": 1.0,
    "brow_raise": 0.0, "brow_l": 0.0, "brow_r": 0.0,
    "mouth_smile": 1.0, "mouth_scale": 1.0, "mouth_wavy": 0.0, "mouth_flat": 0.0,
    "ind_listening": 0.0, "ind_thinking": 0.0, "ind_planning": 0.0, "ind_working": 0.0,
    "ind_approval": 0.0, "ind_completed": 0.0, "ind_error": 0.0, "ind_paused": 0.0,
}

STATE_POSES: dict[AgentState, dict[str, float]] = {
    AgentState.IDLE: {},
    AgentState.LISTENING: {
        "float_amp": 8.0, "head_tilt": -6.0, "head_amp": 1.0,
        "arm_l": 7.0, "arm_r": 7.0, "arm_amp": 2.0, "hand_amp": 6.0,
        "eye_scale": 1.07, "brow_raise": 6.0, "mouth_scale": 0.92,
        "glow": 0.6, "glow_speed": 0.9, "ind_listening": 1.0,
    },
    AgentState.THINKING: {
        "float_amp": 9.0, "head_tilt": 9.0, "head_amp": 1.2,
        "gesture": 1.0, "arm_l": -3.0, "arm_amp": 1.2,
        "brow_raise": 3.0, "brow_l": -7.0, "brow_r": 6.0,
        "mouth_smile": 0.0, "mouth_flat": 1.0,
        "glow": 0.75, "glow_pulse": 0.5, "glow_speed": 1.5, "ind_thinking": 1.0,
    },
    AgentState.PLANNING: {
        "head_tilt": -3.0, "arm_l": 13.0, "arm_r": 13.0, "arm_amp": 3.0, "hand_amp": 8.0,
        "brow_raise": -2.0, "brow_l": 3.0, "brow_r": -3.0, "mouth_scale": 0.86,
        "glow": 0.75, "glow_pulse": 0.45, "glow_speed": 1.2, "ind_planning": 1.0,
    },
    AgentState.WORKING: {
        "float_amp": 6.0, "float_speed": 0.55, "lean_amp": 0.5,
        "head_tilt": 3.0, "head_amp": 0.8,
        "typing": 1.0, "arm_l": -7.0, "arm_r": -7.0, "arm_amp": 0.6, "hand_amp": 1.0,
        "brow_raise": -4.0, "brow_l": 5.0, "brow_r": -5.0, "mouth_scale": 0.8,
        "tail_amp": 1.0, "glow": 0.85, "glow_pulse": 0.45, "glow_speed": 2.2, "ind_working": 1.0,
    },
    AgentState.WAITING_APPROVAL: {
        "float_amp": 7.0, "head_tilt": -4.0, "head_amp": 1.0,
        "arm_l": 4.0, "arm_r": 4.0, "arm_amp": 1.0,
        "eye_scale": 1.05, "brow_raise": 7.0, "mouth_scale": 0.85,
        "glow": 0.55, "glow_speed": 0.8, "ind_approval": 1.0,
    },
    AgentState.COMPLETED: {
        "arm_l": 34.0, "arm_r": 34.0, "wave": 1.0, "hop": 1.0, "arm_amp": 0.0,
        "head_amp": 3.5, "head_speed": 0.7,
        "eye_scale": 1.04, "brow_raise": 9.0, "mouth_scale": 1.18,
        "glow": 1.0, "glow_pulse": 0.25, "glow_speed": 1.6, "ind_completed": 1.0,
    },
    AgentState.ERROR: {
        "float_amp": 6.0, "head_tilt": 13.0, "head_amp": 0.8,
        "arm_l": 9.0, "arm_r": -4.0, "arm_amp": 1.0,
        "brow_raise": 2.0, "brow_l": 12.0, "brow_r": -6.0,
        "mouth_smile": 0.0, "mouth_wavy": 1.0,
        "glow": 0.35, "glow_pulse": 0.25, "glow_speed": 0.5, "ind_error": 1.0,
    },
    AgentState.PAUSED: {
        "float_amp": 4.0, "float_speed": 0.25, "lean_amp": 0.3,
        "head_amp": 0.5, "arm_amp": 0.5, "hand_amp": 0.5, "tail_amp": 0.4,
        "mouth_scale": 0.85, "eye_open": 0.85,
        "glow": 0.22, "glow_pulse": 0.1, "glow_speed": 0.3, "ind_paused": 1.0,
    },
}

# smoothing rates (1/s): larger = faster easing
RATES = {"hop": 5.0, "wave": 4.0, "typing": 6.0}
INDICATOR_RATE = 6.0
DEFAULT_RATE = 3.6

GAZE_MODES = {
    AgentState.IDLE: "wander",
    AgentState.LISTENING: "user",
    AgentState.THINKING: "up",
    AgentState.PLANNING: "orbit",
    AgentState.WORKING: "read",
    AgentState.WAITING_APPROVAL: "user",
    AgentState.COMPLETED: "user",
    AgentState.ERROR: "confused",
    AgentState.PAUSED: "user",
}

BLINK_DURATION = 0.17
PLANNING_ORBIT_SPEED = 0.9      # rad/s, shared with the renderer


@dataclass
class Pose:
    t: float
    state: AgentState
    body_y: float
    lift: float                 # 0 = resting low, 1 = highest point (for the shadow)
    breath: float
    lean: float
    head_tilt: float
    arm_l: float
    arm_r: float
    hand_l: float
    hand_r: float
    tail: list[float]
    glow: float
    look_x: float
    look_y: float
    eye_open: float
    eye_scale: float
    brow_raise: float
    brow_l: float
    brow_r: float
    mouth_smile: float
    mouth_scale: float
    mouth_wavy: float
    mouth_flat: float
    indicators: dict[str, float] = field(default_factory=dict)


class Animator:
    def __init__(self, seed: int | None = None):
        self.rng = random.Random(seed)
        self.state = AgentState.IDLE
        self.cur = dict(BASE)
        self.tgt = dict(BASE)
        self._vel: dict[str, float] = {}
        self.t = 0.0
        self.state_time = 0.0
        self._phase: dict[str, float] = {}
        self._blink_start: float | None = None
        self._next_blink = self.rng.uniform(1.0, 3.0)
        self._double_blink = False
        self.look = [0.0, 0.0]
        self._look_tgt = [0.0, 0.0]
        self._next_gaze = 0.0
        self._read_x = -0.6
        self._pointer: tuple[float, float] | None = None
        self._pointer_near = False

    # ------------------------------------------------------------------ input
    def set_state(self, state: AgentState) -> None:
        if state == self.state:
            return
        self.state = state
        self.tgt = {**BASE, **STATE_POSES.get(state, {})}
        self.state_time = 0.0
        self._next_gaze = self.t            # pick a new gaze immediately
        if self._blink_start is None and self.rng.random() < 0.6:
            self._next_blink = self.t + 0.05   # people blink when they shift attention

    def set_pointer(self, nx: float | None, ny: float | None = None, near: bool = False) -> None:
        """Pointer direction relative to the head, normalised to [-1, 1]."""
        if nx is None:
            self._pointer = None
            self._pointer_near = False
        else:
            self._pointer = (max(-1.0, min(1.0, nx)), max(-1.0, min(1.0, ny or 0.0)))
            self._pointer_near = near

    # ----------------------------------------------------------------- update
    def _adv(self, name: str, speed: float, dt: float) -> float:
        v = (self._phase.get(name, 0.0) + speed * dt) % 10_000.0
        self._phase[name] = v
        return v * TAU

    def update(self, dt: float) -> Pose:
        dt = max(0.0, min(dt, 0.1))
        self.t += dt
        self.state_time += dt
        c = self.cur
        vel = self._vel
        for k, target in self.tgt.items():
            # critically damped spring: eases in *and* out, never overshoots from rest
            rate = INDICATOR_RATE if k.startswith("ind_") else RATES.get(k, DEFAULT_RATE)
            w = rate * 1.7
            e0 = c[k] - target
            v0 = vel.get(k, 0.0)
            decay = math.exp(-w * dt)
            tmp = v0 + w * e0
            c[k] = target + (e0 + tmp * dt) * decay
            vel[k] = (v0 - w * tmp * dt) * decay
            if k.startswith("ind_"):
                c[k] = min(1.0, max(0.0, c[k]))

        fl = self._adv("float", c["float_speed"], dt)
        float_s = math.sin(fl)
        body_y = -c["float_amp"] * float_s
        hop = abs(math.sin(self._adv("hop", 0.85, dt)))
        body_y -= c["hop"] * 30.0 * hop
        lift = 0.5 + 0.5 * float_s * min(1.0, c["float_amp"] / 12.0) + 0.6 * c["hop"] * hop

        breath = 1.0 + c["breath"] * math.sin(self._adv("breath", c["breath_speed"], dt))
        lean = c["lean"] + c["lean_amp"] * math.sin(self._adv("lean", c["lean_speed"], dt))
        hp = self._adv("head", c["head_speed"], dt)
        head = c["head_tilt"] + c["head_amp"] * (math.sin(hp) + 0.45 * math.sin(hp * 0.37 + 1.3))

        ap = self._adv("arm", c["arm_speed"], dt)
        arm_l = c["arm_l"] + c["arm_amp"] * math.sin(ap)
        arm_r = c["arm_r"] + c["arm_amp"] * math.sin(ap + 1.9)
        hand_l = c["hand_l"] + c["hand_amp"] * math.sin(ap * 1.3 + 0.5)
        hand_r = c["hand_r"] + c["hand_amp"] * math.sin(ap * 1.3 + 2.4)

        tp = self._adv("type", 2.4, dt)                      # typing rhythm
        arm_l += c["typing"] * 3.5 * math.sin(tp)
        arm_r += c["typing"] * 3.5 * math.sin(tp + math.pi)
        hand_l += c["typing"] * 11.0 * math.sin(2 * tp)
        hand_r += c["typing"] * 11.0 * math.sin(2 * tp + math.pi)
        lean += c["typing"] * 0.6 * math.sin(tp)

        wp = self._adv("wave", 1.6, dt)                      # celebration wave
        arm_l += c["wave"] * 9.0 * math.sin(wp)
        arm_r += c["wave"] * 9.0 * math.sin(wp + math.pi)
        hand_l += c["wave"] * 12.0 * math.sin(wp + 0.6)
        hand_r += c["wave"] * 12.0 * math.sin(wp + math.pi + 0.6)

        gp = self._adv("tap", 1.3, dt)                       # thoughtful hand gesture
        arm_r += c["gesture"] * 16.0
        hand_r += c["gesture"] * (-38.0 + 6.0 * math.sin(gp))

        tl = self._adv("tail", c["tail_speed"], dt)
        tail = [c["tail_amp"] * (0.55 + 0.25 * i) * math.sin(tl - 0.8 * i) for i in range(5)]

        gl = math.sin(self._adv("glow", c["glow_speed"], dt))
        glow = c["glow"] + c["glow_pulse"] * 0.5 * (1.0 + gl)

        eye_open = c["eye_open"] * (1.0 - 0.94 * self._blink())
        self._gaze(dt)

        return Pose(
            t=self.t, state=self.state, body_y=body_y, lift=max(0.0, min(1.6, lift)),
            breath=breath, lean=lean, head_tilt=head,
            arm_l=arm_l, arm_r=arm_r, hand_l=hand_l, hand_r=hand_r, tail=tail,
            glow=max(0.0, min(1.4, glow)),
            look_x=self.look[0], look_y=self.look[1],
            eye_open=max(0.04, eye_open), eye_scale=c["eye_scale"],
            brow_raise=c["brow_raise"] - 3.0 * (1.0 - eye_open), brow_l=c["brow_l"], brow_r=c["brow_r"],
            mouth_smile=c["mouth_smile"], mouth_scale=c["mouth_scale"],
            mouth_wavy=c["mouth_wavy"], mouth_flat=c["mouth_flat"],
            indicators={k[4:]: v for k, v in c.items() if k.startswith("ind_") and v > 0.003},
        )

    # ------------------------------------------------------------------ blink
    def _blink(self) -> float:
        """Returns eyelid closure 0..1."""
        if self._blink_start is None and self.t >= self._next_blink:
            self._blink_start = self.t
        if self._blink_start is None:
            return 0.0
        p = (self.t - self._blink_start) / BLINK_DURATION
        if p >= 1.0:
            self._blink_start = None
            if self._double_blink:
                self._double_blink = False
                self._next_blink = self.t + 0.12
            else:
                self._next_blink = self.t + self.rng.uniform(2.2, 5.5)
                self._double_blink = self.rng.random() < 0.18
            return 0.0
        return math.sin(math.pi * p)

    # ------------------------------------------------------------------- gaze
    def _gaze(self, dt: float) -> None:
        mode = GAZE_MODES.get(self.state, "wander")
        rng = self.rng
        if mode == "orbit":
            a = self.t * PLANNING_ORBIT_SPEED
            self._look_tgt = [0.85 * math.cos(a), 0.15 + 0.25 * math.sin(a)]
        elif mode == "user":
            if self._pointer is not None:
                self._look_tgt = [0.7 * self._pointer[0], 0.6 * self._pointer[1]]
            else:
                self._look_tgt = [0.0, 0.05]
        elif self.t >= self._next_gaze:
            if mode == "wander":
                if self._pointer is not None and self._pointer_near and rng.random() < 0.6:
                    self._look_tgt = [0.8 * self._pointer[0], 0.7 * self._pointer[1]]
                    self._next_gaze = self.t + rng.uniform(0.8, 2.0)
                elif rng.random() < 0.3:
                    self._look_tgt = [0.0, 0.0]
                    self._next_gaze = self.t + rng.uniform(1.5, 3.5)
                else:
                    self._look_tgt = [rng.uniform(-0.9, 0.9), rng.uniform(-0.6, 0.5)]
                    self._next_gaze = self.t + rng.uniform(1.2, 3.2)
            elif mode == "up":
                self._look_tgt = [0.55 + rng.uniform(-0.2, 0.2), -0.7 + rng.uniform(-0.15, 0.1)]
                self._next_gaze = self.t + rng.uniform(0.7, 1.5)
            elif mode == "read":
                self._read_x += 0.4
                if self._read_x > 0.7:
                    self._read_x = -0.6
                self._look_tgt = [self._read_x, 0.55]
                self._next_gaze = self.t + rng.uniform(0.2, 0.4)
            elif mode == "confused":
                self._look_tgt = [-0.55 + rng.uniform(-0.15, 0.15), -0.45 + rng.uniform(-0.1, 0.1)]
                self._next_gaze = self.t + rng.uniform(1.0, 2.2)
        k = 1.0 - math.exp(-14.0 * dt)
        self.look[0] += (self._look_tgt[0] - self.look[0]) * k
        self.look[1] += (self._look_tgt[1] - self.look[1]) * k
