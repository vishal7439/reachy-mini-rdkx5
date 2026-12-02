"""Show how loud each channel of a recording is, second by second."""
import sys
import wave

import numpy as np

path = sys.argv[1] if len(sys.argv) > 1 else "mic_test.wav"
with wave.open(path) as w:
    rate, channels = w.getframerate(), w.getnchannels()
    audio = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, channels).astype(np.float64)
print(f"{path}: {channels} channel(s), {rate} Hz, {len(audio) / rate:.1f} s")
for c in range(channels):
    x = audio[:, c]
    clipped = np.mean(np.abs(x) >= 32767) * 100
    seconds = np.array_split(x, max(1, len(x) // rate))
    loudness = [20 * np.log10(np.sqrt(np.mean(s ** 2)) / 32768 + 1e-9) for s in seconds]
    print(f"channel {c + 1}: average {np.mean(x):+.0f}, peak {np.abs(x).max():.0f}, "
          f"clipped {clipped:.2f}% of samples")
    print("  loudness per second (dBFS):", " ".join(f"{v:.0f}" for v in loudness))
