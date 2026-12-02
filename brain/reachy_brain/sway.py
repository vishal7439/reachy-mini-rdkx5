"""Head sway while the robot talks, the way the real Reachy Mini does it.

Every piece of the robot's voice passes through this board on its way to the phone, so it is fed
to Pollen's speech tapper (speech_tapper.py). Each 50 ms of voice becomes a small head offset,
which is sent to the daemon at the moment that audio should be coming out of the phone.
"""

from __future__ import annotations

import asyncio
from typing import Callable, Tuple

from .audio import PHONE_OUT_RATE, pcm16_to_float
from .speech_tapper import HOP_MS, SwayRollRT

Offsets = Tuple[float, float, float, float, float, float]
ZERO: Offsets = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


class SpeechSway:
    def __init__(self, apply: Callable[[Offsets], None], latency_s: float = 0.15,
                 enabled: bool = True, sample_rate: int = PHONE_OUT_RATE) -> None:
        self._apply = apply
        self._latency_s = latency_s
        self._enabled = enabled
        self._sample_rate = sample_rate
        self._tapper = SwayRollRT(sample_rate=sample_rate)
        self._cursor = 0.0      # event-loop time at which the next fed sample will be heard
        self._generation = 0    # bumped by reset(), so already scheduled offsets do nothing
        self._hop_s = HOP_MS / 1000.0
        self._settle_handle: "asyncio.TimerHandle | None" = None

    def feed(self, pcm16: bytes) -> None:
        """Robot voice (24 kHz PCM16) that was just sent to the phone."""
        if not self._enabled or not pcm16:
            return
        self._cancel_settle()
        loop = asyncio.get_running_loop()
        samples = pcm16_to_float(pcm16)
        start = max(self._cursor, loop.time() + self._latency_s)
        generation = self._generation
        for i, hop in enumerate(self._tapper.feed(samples)):
            offsets: Offsets = (
                hop["x_mm"] / 1000.0,
                hop["y_mm"] / 1000.0,
                hop["z_mm"] / 1000.0,
                hop["roll_rad"],
                hop["pitch_rad"],
                hop["yaw_rad"],
            )
            loop.call_at(start + i * self._hop_s, self._fire, offsets, generation)
        self._cursor = start + samples.size / float(self._sample_rate)

    def finish(self) -> None:
        """The reply is complete: settle the head when its last sound has played."""
        if not self._enabled:
            return
        loop = asyncio.get_running_loop()
        self._cancel_settle()
        at = max(self._cursor, loop.time()) + self._hop_s
        self._settle_handle = loop.call_at(at, self._settle, self._generation)

    def reset(self) -> None:
        """Interrupted or stopped: forget pending offsets and centre the head now."""
        self._generation += 1
        self._cancel_settle()
        self._cursor = 0.0
        self._tapper.reset()
        if self._enabled:
            self._apply(ZERO)

    def _fire(self, offsets: Offsets, generation: int) -> None:
        if generation == self._generation:
            self._apply(offsets)

    def _cancel_settle(self) -> None:
        if self._settle_handle is not None:
            self._settle_handle.cancel()
            self._settle_handle = None

    def _settle(self, generation: int) -> None:
        self._settle_handle = None
        if generation == self._generation:
            self._tapper.reset()
            self._cursor = 0.0
            self._apply(ZERO)
