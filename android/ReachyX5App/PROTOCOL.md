# What the app sends to the robot

**With the RDK X5 brain (default):** the app connects to the brain's WebSocket (`ws://<X5 IP>:8765/phone`) and sends only microphone audio and a few events; the X5 makes all the daemon calls below itself. That protocol is in `reachy_x5_brain/PROTOCOL.md`. The UDP events in section 2 are still sent in both modes.

**In direct mode** the app talks to the robot itself, as described here.

The app talks to the RDK X5 in two ways:

1. **HTTP** to Pollen's Reachy Mini daemon (default port 8000), for moves. These are the daemon's own endpoints, so they work unchanged once the PCA9685 backend drives the servos.
2. **UDP events** (default port 8766), for things that change many times a second: speech loudness and who is talking. They are fire-and-forget. Nothing breaks if nothing on the X5 listens yet.

## 1. HTTP calls to the daemon

| When | Request |
|---|---|
| Every 5 s (status line) | `GET /api/daemon/status` |
| Start talking | `POST /api/move/play/wake_up` |
| `play_emotion`, `dance`, Test robot | `POST /api/move/play/recorded-move-dataset/pollen-robotics/reachy-mini-emotions-library/{move}`. The answer `{"uuid": ...}` is kept so the move can be stopped. |
| `stop_emotion`, `stop_dance` | `POST /api/move/stop` with `{"uuid": "<last move>"}` |
| `move_head` | `POST /api/move/goto` with the body below |
| `head_tracking` | `POST /api/media/tracking/enable` or `POST /api/media/tracking/disable` |
| `go_to_sleep` | `POST /api/move/play/goto_sleep` |

`move_head` body (angles in radians, positions in metres; left = yaw +40°, right = yaw −40°, up = pitch −30°, down = pitch +30°, the same angles as Pollen's tool):

```json
{
  "head_pose": {"x": 0.0, "y": 0.0, "z": 0.0, "roll": 0.0, "pitch": 0.0, "yaw": 0.698},
  "antennas": [0.0, 0.0],
  "body_yaw": 0.0,
  "duration": 1.0,
  "interpolation": "minjerk"
}
```

`volume_control` changes the phone's call volume, because the phone is the speaker.

## 2. UDP events

Each datagram is one small JSON object, sent to `<robot IP>:8766`.

| Event | When | Meaning |
|---|---|---|
| `{"t":"level","db":-23.4}` | Every 50 ms while the robot's voice plays | Loudness (dBFS) of the 50 ms of voice that is leaving the speaker right now. The app times it to the playback, not to when the audio arrived from Google. Speech is roughly −35 to −10. |
| `{"t":"bot","speaking":true}` | The robot starts or stops talking | The `false` comes 250 ms after the last sound, so short pauses between words do not count as stopping. |
| `{"t":"user","speaking":true}` | You start or stop talking | From the phone's own loudness detector, which is quicker than waiting for Gemini. |

### How the X5 side will use them

- `level` drives a small head sway while the robot talks, like Pollen's speech wobble. The daemon already has a hook for this: `backend.set_speech_offsets((x, y, z, roll, pitch, yaw))`.
- `user speaking: true` can trigger a listening pose (for example antennas up, sway stopped).
- `bot speaking: false` lets the head settle back.

### Quick test on the X5

This only prints the events, to check that they arrive:

```python
import json, socket

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 8766))
while True:
    data, addr = sock.recvfrom(2048)
    print(addr[0], json.loads(data))
```
