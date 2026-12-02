"""Small PCM helpers. The phone sends 16 kHz 16-bit mono and plays 24 kHz 16-bit mono."""

from __future__ import annotations

import numpy as np

PHONE_IN_RATE = 16_000
PHONE_OUT_RATE = 24_000


def pcm16_to_float(data: bytes) -> np.ndarray:
    """Little-endian 16-bit PCM -> float32 in [-1, 1]."""
    usable = len(data) - (len(data) % 2)
    return np.frombuffer(data[:usable], dtype="<i2").astype(np.float32) / 32768.0


def float_to_pcm16(samples: np.ndarray) -> bytes:
    clipped = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def resample(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Linear-interpolation resampling. Good enough for speech between 16, 22.05 and 24 kHz."""
    samples = np.asarray(samples, dtype=np.float32)
    if src_rate == dst_rate or samples.size == 0:
        return samples
    duration = samples.size / float(src_rate)
    count = max(1, int(round(duration * dst_rate)))
    positions = np.arange(count, dtype=np.float64) * (src_rate / float(dst_rate))
    return np.interp(positions, np.arange(samples.size, dtype=np.float64), samples).astype(np.float32)


def chunks(data: bytes, size: int):
    """Split bytes into pieces of at most `size` bytes (kept on whole 16-bit samples)."""
    size -= size % 2
    for start in range(0, len(data), size):
        yield data[start:start + size]
