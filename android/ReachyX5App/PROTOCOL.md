# What the app sends to the robot (0.3)

The app talks only to the RDK X5 brain (default port 8765). The X5 makes every call to Pollen's daemon itself, so the app never talks to the daemon. The brain's full protocol is in [`brain/PROTOCOL.md`](../../brain/PROTOCOL.md).

Since 0.3 there is no direct mode and no UDP events: the old Gemini mode, the daemon calls and the UDP head-sway events (port 8766) were removed. The X5 sways the head from its own voice.

## 1. Finding the robot (no token)

| When | Request |
|---|---|
| The robot is not answering at its saved address (three checks in a row), at most every 20 s | `GET http://<each address>:8765/` on the phone's own local networks (a.b.c.1 to a.b.c.254), the saved address first, 48 at a time, 1.5 s limit each |

The brain answers this page with plain text starting `Reachy X5 brain`. That page needs no token, so the brain token is never sent while searching. The first address that answers is saved as the robot's address.

## 2. Watching the robot (token)

| When | Request |
|---|---|
| Every 2 s while not connected, every 5 s while connected | `GET /status` with `Authorization: Bearer <brain token>` |

When the brain answers, the app shows **connected** and, with **Start talking by itself** on, starts the conversation. During a conversation the X5 pushes its status over the WebSocket instead.

## 3. The conversation

`ws://<X5 IP>:8765/phone` with the token. The phone sends microphone audio (16 kHz PCM16) and these events:

| Event | Meaning |
|---|---|
| `{"t":"hello", ...}` | First message, with the greeting choice. |
| `{"t":"user","speaking":true}` | You start or stop talking (the phone's own loudness detector). |
| `{"t":"bot","speaking":true}` | The robot's voice starts or stops playing on the phone. |
| `{"t":"test_robot"}` | **Test robot (nod)** during a conversation. |

The X5 sends back the robot's voice (24 kHz PCM16) and events: `status`, `user_text`, `bot_text`, `interrupted`, `turn_complete`, `tool`, `volume`, `error`, `wake`, `set_mode`, `set_voice`, `moves`, `action`.

If the link drops, the app reconnects by itself (after 1 s, 2 s, then every 3 s) for as long as the robot is away. It stops only for a wrong token (HTTP 401) or when another phone has taken over (close code 4000).

## 4. Buttons (token)

| Button | Request |
|---|---|
| Auto / Online / Offline | `POST /mode?mode=auto` (or `online`, `offline`) |
| Controls tab | `POST /action` with `{"name": "...", "args": {...}}` |
| All moves list | `GET /moves` |
| Voice row (opening the Controls tab) | `GET /voice` |
| Voice buttons | `POST /voice?style=normal` (or `small`, `cute`, `gentle`, `playful`) |
| Test robot (nod) without a conversation | `POST /test_robot` |

`/voice` needs brain 0.4. With an older brain the voice row still shows the five built-in names, and pressing one says the brain must be updated.
