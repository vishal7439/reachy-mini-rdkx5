"""Voice styles (added in 0.4): small, cute, gentle and playful robot.

All styles use the same Piper voice on the X5. A style changes its pitch and speed, adds a light
"robot" ring-modulation effect, sets how lively the robot moves, and adds a line of personality
to the prompt (for Groq and for the local Qwen alike).

Pitch without changing the speed: the voice is made slower by the pitch factor, then played that
much faster (resampled), which raises the pitch and brings the speed back. It costs a little more
CPU for higher voices (the voice is made longer first).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

import numpy as np


@dataclass(frozen=True)
class VoiceStyle:
    name: str
    label: str
    pitch: float        # 1.0 = Piper's own voice; 1.4 = 40 % higher
    speed: float        # speaking rate (1.0 = Piper's own)
    robot: float        # 0 = clean voice, 0.25 = clearly robotic
    gain: float         # loudness
    alive: float        # how big the live movements are (1.0 = normal)
    personality: str    # added to the prompt


STYLES: Dict[str, VoiceStyle] = {
    "normal": VoiceStyle("normal", "Normal", 1.0, 1.0, 0.0, 1.0, 1.0, ""),
    "small": VoiceStyle(
        "small", "Small robot", 1.22, 1.08, 0.18, 1.0, 1.0,
        "You are a small robot with a bright little voice: keep answers extra short and cheerful."),
    "cute": VoiceStyle(
        "cute", "Cute robot", 1.42, 1.04, 0.10, 1.0, 1.15,
        "You are a cute, sweet little robot: friendly, curious and a bit shy, with happy little "
        "exclamations like 'ooh' and 'yay'."),
    "gentle": VoiceStyle(
        "gentle", "Gentle robot", 1.06, 0.90, 0.0, 0.85, 0.6,
        "You are a gentle robot: calm, soft and kind. Speak warmly and slowly, and move calmly."),
    "playful": VoiceStyle(
        "playful", "Playful robot", 1.30, 1.12, 0.22, 1.0, 1.5,
        "You are a playful robot full of emotions: lively, funny and expressive. Use an emotion tag "
        "and a move tag in most answers, and react strongly: surprised, excited, sad or loving."),
}

DEFAULT_STYLE = "normal"
RING_HZ = 55.0  # the robot effect: the voice is modulated by a 55 Hz tone


def get(name: str) -> VoiceStyle:
    return STYLES.get((name or "").strip().lower(), STYLES[DEFAULT_STYLE])


def names() -> List[str]:
    return list(STYLES.keys())


def listing() -> List[Dict[str, str]]:
    return [{"style": s.name, "label": s.label} for s in STYLES.values()]


def synth_speed(style: VoiceStyle, base_speed: float = 1.0) -> float:
    """The speed to ask Piper for, so that after the pitch change it talks at style.speed."""
    return max(0.3, base_speed * style.speed / max(0.5, style.pitch))


def lowpass(samples: np.ndarray, cutoff: float) -> np.ndarray:
    """Windowed-sinc low-pass; cutoff is a fraction of the sample rate (0 to 0.5)."""
    if samples.size == 0 or cutoff >= 0.5:
        return samples
    taps = 31
    n = np.arange(taps) - (taps - 1) / 2.0
    kernel = 2.0 * cutoff * np.sinc(2.0 * cutoff * n) * np.hamming(taps)
    kernel /= kernel.sum()
    return np.convolve(samples, kernel, mode="same").astype(np.float32)


def apply(samples: np.ndarray, rate: int, style: VoiceStyle, out_rate: int) -> np.ndarray:
    """Piper's audio at `rate` -> the styled voice at `out_rate` (float32, -1..1)."""
    x = np.asarray(samples, dtype=np.float32)
    if x.size == 0:
        return x
    if style.robot > 0:
        t = np.arange(x.size, dtype=np.float32) / float(rate)
        a = float(min(0.5, style.robot))
        x = x * ((1.0 - a) + a * np.cos(2.0 * np.pi * RING_HZ * t, dtype=np.float32))
    if style.gain != 1.0:
        x = x * float(style.gain)
    # Played at rate*pitch: higher and shorter. Filter first so nothing folds back above out_rate/2.
    src_rate = rate * max(0.5, style.pitch)
    if src_rate > out_rate:
        x = lowpass(x, 0.45 * out_rate / src_rate)
    count = max(1, int(round(x.size / src_rate * out_rate)))
    positions = np.arange(count, dtype=np.float64) * (src_rate / float(out_rate))
    y = np.interp(positions, np.arange(x.size, dtype=np.float64), x).astype(np.float32)
    return np.clip(y, -1.0, 1.0)
