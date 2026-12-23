"""Live movement: the robot moves its servos while you talk with it (0.4; all nine servos since 0.5).

    idle       it breathes, its antennas hang a little to the sides and sway, and now and then it
               glances to one side
    listening  the moment you start to talk its antennas spring up, its head tilts and its body
               turns; while you go on talking it nods and tilts the other way every few seconds,
               and holds still in between so its servos do not disturb the microphone
    thinking   while the answer is written: head up and to one side, antennas swinging
    speaking   the head sways with its voice (Pollen's speech sway), the antennas follow the
               loudness and the body turns gently from side to side

How it mixes with everything else:
- Head: small offsets on top of whatever pose the robot holds (the channel Pollen's speech sway
  uses), so they add to moves, emotions and head tracking instead of fighting them.
- Antennas and body: live targets around the pose the robot was last told to hold. They pause
  while a move (an emotion, a dance, "look left") plays, and start again from wherever it ended.
- Everything stops at once on the emergency stop, while the motors are off, or with ALIVE=off.
"""

from __future__ import annotations

import asyncio
import logging
import math
import random
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from .sway import ZERO, Offsets

log = logging.getLogger("reachy_brain.alive")

Pair = Tuple[float, float]          # antennas: (right, left) in radians; outwards is (-, +)

RATE_HZ = 25.0
HEAD_SMOOTH_S = 0.28                # how fast each part glides to a new pose
HEAD_PERK_S = 0.12                  # ... in the first moment after you start to talk
ANTENNA_SMOOTH_S = 0.10
BODY_SMOOTH_S = 0.45
BODY_MAX_RATE = math.radians(45.0)  # per second: the body carries the whole robot
PERK_S = 0.5                        # the quick reaction when you start to talk
CALM_AFTER_S = 30.0                 # after this much silence the antennas rest (and the servos too)

MAX_XYZ_M = 0.007                   # clamps for the head offsets
MAX_ROLL = math.radians(13.0)
MAX_PITCH = math.radians(13.0)
MAX_YAW = math.radians(16.0)
MAX_ANTENNA_OUT = math.radians(70.0)  # absolute, inside the servo limits (80 degrees)
MAX_ANTENNA_IN = math.radians(12.0)   # past straight up, so the two antennas never meet
IDLE_EARS = math.radians(25.0)        # how far they hang outwards while nobody talks
MAX_BODY_SWAY = math.radians(14.0)  # around the direction the body was told to hold

STATES = ("idle", "listening", "thinking", "speaking")


@dataclass(frozen=True)
class Live:
    """One tick. antennas and body are None while a move plays (then the daemon drives them)."""
    offsets: Offsets
    antennas: Optional[Pair] = None
    body: Optional[float] = None


def _limit(value: float, most: float) -> float:
    return max(-most, min(most, value))


def _clamp(o: Offsets) -> Offsets:
    x, y, z, roll, pitch, yaw = o
    return (_limit(x, MAX_XYZ_M), _limit(y, MAX_XYZ_M), _limit(z, MAX_XYZ_M),
            _limit(roll, MAX_ROLL), _limit(pitch, MAX_PITCH), _limit(yaw, MAX_YAW))


def _bump(t: float, length: float) -> float:
    """0 -> 1 -> 0, smoothly, over `length` seconds; 0 outside."""
    return math.sin(math.pi * t / length) ** 2 if 0.0 <= t <= length else 0.0


class AliveMotion:
    """Works out the live pose 25 times a second and hands it to `apply`.

    allowed()  the robot may move now (talking, motors on, no emergency stop)
    free()     no move is playing, so the antennas and body may be driven too
    present()  where the antennas and body are now, or None when unknown
    base()     the antennas and body direction the robot was last told to hold
    resting()  it waits for its wake word: only quiet breathing
    scale()    how lively: the voice style times ALIVE_SIZE
    """

    def __init__(self, apply: Callable[[Live], None], allowed: Callable[[], bool],
                 free: Callable[[], bool] = lambda: True,
                 present: Callable[[], Optional[Tuple[Pair, float]]] = lambda: None,
                 base: Callable[[], Tuple[Pair, float]] = lambda: ((0.0, 0.0), 0.0),
                 resting: Callable[[], bool] = lambda: False,
                 scale: Callable[[], float] = lambda: 1.0,
                 rng: Optional[random.Random] = None) -> None:
        self._apply = apply
        self._allowed = allowed
        self._free = free
        self._present = present
        self._base = base
        self._resting = resting
        self._scale = scale
        self._rng = rng or random.Random()
        self.state = "idle"
        self._since = 0.0            # when this state started
        self._new_state = True
        self._side = 1.0             # which way it tilts this time
        self._last_active = 0.0      # the last time anyone talked
        self._touched = False
        self._speaking_until = 0.0
        self._sway: Offsets = ZERO
        self._energy = 0.0           # loudness of its own voice, 0 to 1
        self._energy_slow = 0.0
        self._head = [0.0] * 6
        self._antennas = [0.0, 0.0]
        self._body = 0.0
        self._joined = False         # antennas and body: False until taken over from a move
        self._glance = 0.0
        self._glance_until = 0.0
        self._next_glance = 0.0
        self._twitch_at = 0.0
        self._twitch_right = True
        self._sent_zero = True

    # ------------------------------------------------------------------ inputs

    def set_sway(self, offsets: Offsets) -> None:
        """The speech sway (from sway.py); added on top of the live pose."""
        self._sway = offsets

    def set_state(self, state: str) -> None:
        if state not in STATES or state == self.state:
            return
        log.debug("Alive: %s -> %s", self.state, state)
        self.state = state
        self._new_state = True
        if state in ("listening", "thinking"):
            self._side = self._rng.choice((-1.0, 1.0))

    def touch(self) -> None:
        """Something happened (it woke up, the app connected): be lively for a while."""
        self._touched = True

    def speaking_until(self, at: float) -> None:
        """The robot's voice plays until loop time `at`; back to idle after that."""
        self._speaking_until = max(self._speaking_until, at)
        if self.state != "speaking":
            self.set_state("speaking")

    # ------------------------------------------------------------------ the pose for this moment

    def target(self, now: float) -> Tuple[Offsets, Pair, float]:
        """(head offsets, antennas, body), without the speech sway; antennas and body are relative."""
        if self.state == "speaking" and now >= self._speaking_until:
            self.set_state("idle")
        if self._new_state:
            self._new_state = False
            self._since = now
        if self.state != "idle" or self._touched:
            self._last_active, self._touched = now, False
        u = now - self._since
        k = max(0.0, float(self._scale()))
        side = self._side
        rad = math.radians
        wave = math.sin(2.0 * math.pi * now / 7.0)  # breathing, one breath every 7 s

        if self.state == "listening":
            perk = math.exp(-u / 0.2)
            rounds, part = divmod(max(0.0, u - 1.8), 3.0)   # a nod at 1.8 s, 4.8 s, 7.8 s ...
            nod = _bump(part, 0.55) if u >= 1.8 else 0.0
            if u >= 1.8 and int(rounds) % 2 == 0:
                side = -side                                # ... and then it tilts the other way
            head = (0.0, 0.0, 0.002 + 0.004 * perk, side * rad(10.0), rad(-6.0) + rad(9.0) * nod, 0.0)
            up = rad(10.0) + rad(8.0) * perk - rad(12.0) * nod   # straight up, from hanging outwards
            return self._scaled(head, (up, -up), side * rad(8.0), k)

        if self.state == "thinking":
            swing = rad(16.0) * math.sin(2.0 * math.pi * 0.7 * u)
            head = (0.0, 0.0, 0.0, -side * rad(8.0), rad(-8.0),
                    side * rad(9.0) + rad(3.0) * math.sin(2.0 * math.pi * u / 3.0))
            return self._scaled(head, (rad(-12.0) + swing, rad(12.0) + swing), side * rad(7.0), k)

        if self.state == "speaking":
            beat = 2.0 * math.pi * 1.5 * u
            size = rad(18.0) * self._energy
            head = (0.0, 0.0, 0.0015 * wave, 0.0, rad(-1.5), 0.0)
            ears = (rad(-4.0) + size * math.sin(beat), rad(4.0) + size * math.sin(beat + 0.9))
            body = rad(10.0) * self._energy_slow * math.sin(2.0 * math.pi * 0.23 * u)
            return self._scaled(head, ears, body, k)

        # idle
        yaw = 0.0
        if now >= self._next_glance:
            if self._next_glance > 0.0:
                self._glance = self._rng.choice((-1.0, 1.0)) * rad(self._rng.uniform(6.0, 10.0))
                self._glance_until = now + self._rng.uniform(1.2, 2.4)
            self._next_glance = now + self._rng.uniform(7.0, 14.0)
        if now < self._glance_until:
            yaw = self._glance
        head = (0.0, 0.0, 0.004 * wave, 0.0, rad(1.6) * math.sin(2.0 * math.pi * now / 7.0 + 0.6), yaw)
        if self._resting():
            return self._scaled((0.0, 0.0, 0.003 * wave, 0.0, head[4], 0.0), (0.0, 0.0), 0.0, k)
        if now - self._last_active < CALM_AFTER_S:
            flap = rad(10.0) * math.sin(2.0 * math.pi * 0.5 * now)   # Pollen's breathing antennas
            ears = (-IDLE_EARS + flap, IDLE_EARS - flap)
        else:  # nobody has talked for a while: rest, with a flick now and then
            if now >= self._twitch_at + 0.4:
                self._twitch_at = now + self._rng.uniform(10.0, 20.0)
                self._twitch_right = self._rng.random() < 0.5
            flick = rad(24.0) * _bump(now - self._twitch_at, 0.4)
            ears = (-IDLE_EARS + (flick if self._twitch_right else 0.0),
                    IDLE_EARS - (0.0 if self._twitch_right else flick))
        return self._scaled(head, ears, 0.6 * yaw, k)

    @staticmethod
    def _scaled(head: Offsets, antennas: Pair, body: float, k: float) -> Tuple[Offsets, Pair, float]:
        return (tuple(v * k for v in head),  # type: ignore[return-value]
                (antennas[0] * k, antennas[1] * k), body * k)

    # ------------------------------------------------------------------ loop

    def _follow_voice(self, dt: float) -> None:
        """How loud its own voice is now, taken from the speech sway (which follows the loudness)."""
        _, _, _, roll, pitch, yaw = self._sway
        loud = min(1.0, (abs(pitch) / 0.08 + abs(yaw) / 0.13 + abs(roll) / 0.04) / 1.6)
        rise = loud > self._energy
        self._energy += (loud - self._energy) * (1.0 - math.exp(-dt / (0.08 if rise else 0.35)))
        self._energy_slow += (loud - self._energy_slow) * (1.0 - math.exp(-dt / 0.7))

    def step(self, now: float, dt: float) -> Optional[Live]:
        """One tick: what to send, or None when nothing needs sending."""
        if not self._allowed():
            self._joined = False
            if self._sent_zero:
                return None
            self._head = [0.0] * 6
            self._sent_zero = True
            return Live(ZERO)
        self._sent_zero = False
        dt = max(0.001, min(0.2, dt))
        self._follow_voice(dt)
        head, antennas, body = self.target(now)

        perk = self.state == "listening" and now - self._since < PERK_S
        alpha = 1.0 - math.exp(-dt / (HEAD_PERK_S if perk else HEAD_SMOOTH_S))
        for i in range(6):
            self._head[i] += (head[i] - self._head[i]) * alpha
        offsets = _clamp(tuple(c + s for c, s in zip(self._head, self._sway)))  # type: ignore[arg-type]

        if not self._free():
            self._joined = False     # a move is playing: the daemon drives the antennas and body
            return Live(offsets)
        base_antennas, base_body = self._base()
        if not self._joined:         # take over from exactly where the robot is now
            seen = self._present()
            if seen is not None:
                self._antennas, self._body = [seen[0][0], seen[0][1]], seen[1]
            else:
                self._antennas, self._body = [base_antennas[0], base_antennas[1]], base_body
            self._joined = True
        alpha = 1.0 - math.exp(-dt / ANTENNA_SMOOTH_S)
        for i, outwards in enumerate((-1.0, 1.0)):       # right, left
            goal = outwards * (base_antennas[i] + antennas[i])
            goal = outwards * max(-MAX_ANTENNA_IN, min(MAX_ANTENNA_OUT, goal))
            self._antennas[i] += (goal - self._antennas[i]) * alpha
        goal = base_body + _limit(body, MAX_BODY_SWAY)
        change = (goal - self._body) * (1.0 - math.exp(-dt / BODY_SMOOTH_S))
        self._body += _limit(change, BODY_MAX_RATE * dt)
        return Live(offsets, (self._antennas[0], self._antennas[1]), self._body)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        last = loop.time()
        while True:
            await asyncio.sleep(1.0 / RATE_HZ)
            now = loop.time()
            try:
                live = self.step(now, now - last)
                if live is not None:
                    self._apply(live)
            except Exception:
                log.exception("Live movement step failed")
            last = now
