# Phone ↔ RDK X5 brain

The brain listens on port **8765** (`LISTEN_PORT`). If `PHONE_TOKEN` is set, every request must carry it, either as the header `Authorization: Bearer <token>` or as `?token=<token>`.

## HTTP

| Request | Answer |
|---|---|
| `GET /` | Plain text: "Reachy X5 brain … is running". |
| `GET /status` | `{"t":"status","brain":"idle|connecting|online|offline","brain_mode":"auto|online|offline","detail":"…","online_model":"…","online_provider":"groq","voice_style":"normal","alive":true,"ai_moves":true,"offline_ready":true,"robot":true,"robot_error":"","motors":"enabled","asleep":false,"error":"","version":"0.5.0","talking":true,"awake":false,"wake_word":"Hey Reachy","estop":false}` |
| `POST /test_robot` | Checks the servo daemon and its servo board, then plays Pollen's `yes1` nod. Answer: `{"ok":true,"robot":true,"daemon":"http://127.0.0.1:8100"}`, or `{"ok":false,"error":"The servo board is not answering …",…}`. |
| `GET /mode`, `POST /mode?mode=offline` | Read or switch the brain mode (`auto`, `online`, `offline`). The choice is saved in `brain.env`. |
| `POST /action?name=…` | One of the app's buttons (see "Actions" below). Extra query values are the action's arguments, for example `?name=head&direction=left`. A JSON body `{"name":"head","args":{"yaw":20}}` also works. |
| `GET /voice`, `POST /voice?style=cute` | `{"voice_style":"cute","voices":[{"style":"normal","label":"Normal"},…]}`; POST answers like `set_voice` below. |
| `GET /moves` | `{"moves":["amazed1",…],"source":"daemon"}`: every recorded move the robot can play. |

New in 0.5: `robot` is true only when the daemon runs **and** drives the servo board; otherwise `robot_error` says why, in words for the user. `motors` is `enabled`, `disabled` or empty (unknown). `asleep` is true after the robot was sent to sleep.

New in 0.2: `talking` (the brain is in a conversation), `awake` (with the wake word on: `false` while waiting for "Hey Reachy"), `wake_word` (the phrase, or empty when the wake word is off) and `estop` (the emergency stop is on; since 0.5 a restart of the brain keeps it on, until `wake_up` or `motors_on`, or until the board is switched off and on).

## WebSocket `/phone`

One phone at a time. A new connection replaces the old one.

### Phone → X5

| Message | Meaning |
|---|---|
| `{"t":"hello","app":"reachy-x5-android","greet":true,"talk":true,"in_rate":16000,"out_rate":24000}` | Sent first. `greet` asks the robot to say hello. `talk:false` (new in 0.2) connects for the buttons only, without a conversation. Without `talk`, the conversation starts at once, as before. |
| binary | Microphone audio: 16-bit little-endian mono PCM at 16 kHz, any length (the app sends 40 ms = 1280 bytes). |
| `{"t":"user","speaking":true}` | The phone's own detector heard you start or stop. Optional; the brain uses it to avoid switching brains mid-sentence. |
| `{"t":"bot","speaking":false}` | The phone started or stopped playing the robot's voice. Optional. |
| `{"t":"test_robot"}` | Nod; answered with `{"t":"test_robot","ok":true}` or `{"t":"test_robot","ok":false,"error":"…"}`. |
| `{"t":"ping"}` | Answered with `{"t":"pong"}`. |
| `{"t":"set_mode","mode":"offline"}` | Switch the brain: `auto`, `online` or `offline` (saved in `brain.env`). Answered with `{"t":"set_mode","ok":true,"brain_mode":"offline","saved":true}`. |
| `{"t":"talk","on":true,"greet":false}` | New in 0.2. Start or stop the conversation; the phone stays connected. Answered with `{"t":"talk","on":true}`. |
| `{"t":"action","name":"head","args":{"direction":"left"}}` | New in 0.2. One of the buttons below. Answered with `{"t":"action","name":"head","ok":true,"message":"…"}` or `{"t":"action","name":"head","ok":false,"error":"…"}`. |
| `{"t":"set_voice","style":"cute"}` | New in 0.4. Voice style: `normal`, `small`, `cute`, `gentle` or `playful` (saved in `brain.env`). Answered with `{"t":"set_voice","ok":true,"voice_style":"cute","label":"Cute robot","saved":true}`. |
| `{"t":"list_voices"}` | New in 0.4. Answered with `{"t":"voices","voices":[{"style":"normal","label":"Normal"},…],"voice_style":"cute"}`. |
| `{"t":"text","text":"Tell me a joke"}` | New in 0.3.1. A typed question, answered like a spoken one (ignored while the robot is talking). |
| `{"t":"list_moves"}` | New in 0.2. Answered with `{"t":"moves","moves":[…],"source":"daemon"}` (or `"built-in list"` when the daemon cannot list them). |

### X5 → Phone

| Message | Meaning |
|---|---|
| binary | The robot's voice: 16-bit little-endian mono PCM at 24 kHz. Play it in order. |
| `{"t":"status",…}` | Same fields as `GET /status`. Sent on connect and whenever the brain or robot state changes. |
| `{"t":"user_text","text":"…"}` | What the robot heard you say (may arrive in pieces). |
| `{"t":"bot_text","text":"…"}` | What the robot is saying (may arrive in pieces). |
| `{"t":"interrupted"}` | You interrupted the robot: drop all voice not yet played. |
| `{"t":"turn_complete"}` | The robot finished its answer. |
| `{"t":"tool","name":"play_emotion","args":{"emotion":"happy"}}` | A robot action, for display. |
| `{"t":"volume","percent":70}` | Set the phone's speaker volume. |
| `{"t":"error","message":"…"}` | Something to show the user, for example why it switched to offline, or that the servo board is not answering (0.5, once per conversation). |
| `{"t":"wake","awake":true,"reason":"wake word"}` | New in 0.2. The robot heard "Hey Reachy" (or the Listen button, `"reason":"button"`) and is listening. `"awake":false` means it waits for its name again. A short beep comes as normal voice audio. |

## Actions (new in 0.2)

| `name` | `args` | What it does |
|---|---|---|
| `emergency_stop` | | All servos limp at once, then any running move is cancelled. Every move is refused until `wake_up` or `motors_on`. Since 0.5 the answer is `"ok":false` when the servo board did not confirm it: then use the hardware button. |
| `wake_up` | | Clears the emergency stop, switches the motors on and plays the wake-up move. |
| `motors_on` | | Clears the emergency stop and switches the motors on, without moving. |
| `sleep` | | Pollen's go-to-sleep move. The robot wakes again for a sentence it understands (0.5), or for `wake_up`. |
| `stop` | | Cancels every running move. |
| `listen` | | Start listening now, as if you had said "Hey Reachy" (only while talking). |
| `nod` | | Pollen's `yes1` nod. |
| `play_move` | `move`: a name from `list_moves` | Plays that recorded move. |
| `play_emotion` | `emotion`: an emotion name or `random` | Same as the robot's own emotion tool. |
| `dance` | | One of Pollen's dance moves. |
| `head` | `direction`: `left`, `right`, `up`, `down`, `front`; or `yaw`, `pitch`, `roll` in degrees | Moves only the head (yaw ±45°, pitch ±30°, roll ±20°). |
| `body` | `yaw` in degrees, + is left | Turns only the body (±80°). |
| `antennas` | `pose`: `up`, `rest`, `wiggle`; or `right`, `left` in degrees | Moves only the antennas (±80°). |

Moves need the robot daemon. A move button switches the motors on first, because the robot may be limp, for example after Sleep. Since 0.5, talking to the robot does the same (`WAKE_ON_TALK`), but never after an emergency stop.

The reply time shown in the app is measured from the last moment the phone heard you to the first voice packet that comes back.
