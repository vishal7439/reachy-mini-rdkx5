# Reachy X5 brain (0.5)

The voice brain of the Reachy Mini clone, running on the **RDK X5**. The phone only lends its ears and mouth: it streams its echo-cancelled microphone to the X5 over Wi-Fi and plays back what the X5 sends.

```
 Phone ("Reachy X5" app)                   RDK X5 (this service, port 8765)
  microphone, echo-cancelled ── Wi-Fi ──►  Silero VAD → SenseVoice → reply → Piper voice
  loudspeaker               ◄── Wi-Fi ───          the reply: Groq online, or Qwen2.5-3B on the X5
                                           └─► Pollen's daemon: moves, emotions, live movement
```

- **Online:** Groq writes the replies. The robot hears you and speaks on the X5 itself, so only text goes to Groq. The API key lives only on the X5.
- **Offline:** everything runs on the X5, with no internet. It is slower and simpler, but the robot keeps talking and moving.
- **Auto mode:** Groq writes each reply. When it cannot (no internet, its rate limit), the local Qwen writes that reply, and Groq is tried again after a pause.
- **It moves while it talks with you:** all nine servos react when you talk, while it thinks and while it answers ([below](#moving-while-you-talk)).

## What you need

- RDK X5 with RDK OS 3.5 (Ubuntu 22.04). Its Python 3.10 is enough.
- Internet for the setup, and for the online brain.
- About 3 GB of free disk space for the models.

## Install (one time)

1. **Clone the repository on the X5** as the `sunrise` user. The service files expect this path:
   ```bash
   git clone https://github.com/vishal7439/reachy-mini-rdkx5 ~/reachy-mini-rdkx5
   cd ~/reachy-mini-rdkx5/brain
   ```
2. **Install the Python environment.** This also makes `brain.env` from the example, readable only by you:
   ```bash
   bash scripts/setup.sh
   ```
3. **Fill in `brain.env`:**
   - Your Groq key from https://console.groq.com/keys. This asks for it without showing it on screen:
     ```bash
     bash scripts/set_groq_key.sh
     ```
   - `PHONE_TOKEN`: a random password that the phone app must also use. Make one with `python3 -c "import secrets; print(secrets.token_urlsafe(16))"`, then add it with `nano brain.env`.
4. **Download the models** (about 2.6 GB, most of it Qwen2.5-3B) and the optional wake word model (17 MB):
   ```bash
   bash scripts/download_offline_models.sh
   bash scripts/download_wake_word.sh
   ```
5. **Build llama.cpp** for the offline language model (10 to 20 minutes):
   ```bash
   bash scripts/install_llama_cpp.sh
   ```

The online brain also needs the speech models from step 4. You can skip step 5 if you set `BRAIN_MODE=online`.

## Run it

Start everything at boot with the three service files: the servo daemon (set it up first, see [`../daemon/README.md`](../daemon/README.md)), llama-server and the brain. Edit the paths first if your user is not `sunrise`.

```bash
sudo cp scripts/reachy-daemon.service scripts/llama-server.service scripts/reachy-brain.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now reachy-daemon llama-server reachy-brain
journalctl -u reachy-brain -f      # live log
```

Later, `sudo ./robot.sh status`, `start`, `stop` and `recover` in the repository's main folder handle all three at once.

To try the brain by hand instead, run `venv/bin/python -m reachy_brain`. `venv/bin/python -m reachy_brain --check` prints the settings, with the secrets hidden, and checks the models.

**Test without the phone:**

```bash
venv/bin/python tools/check_brain.py --token YOUR_PHONE_TOKEN     # says hello, saved to greeting.wav
venv/bin/python tools/talk_offline.py --ask "What can you do?"    # one offline question and answer
```

**Connect the phone:** build and open the app ([`../android/ReachyX5App`](../android/ReachyX5App/README.md)), enter your `PHONE_TOKEN` in its Settings and press **Save**. App 0.3 finds the X5 on the Wi-Fi, connects and starts talking by itself.

## Moving while you talk

With `ALIVE=on`, the robot moves all through a conversation:

| Moment | Head (6 neck servos) | Antennas | Body |
|---|---|---|---|
| Waiting | Slow breathing, a glance to one side now and then | Hang a little outwards and sway; they rest after 30 s of silence | Turns a little with the glances |
| **You talk** | Tilts at once; every 3 s a nod, then it tilts the other way | Spring up within a quarter of a second | Turns about 8° |
| It thinks | Looks up and to one side | Swing from side to side | Turns about 7° |
| **It answers** | Sways with its own voice (Pollen's speech sway) | Follow the loudness of its voice | Turns gently from side to side |

- **Talking wakes it up (0.5).** If the servos are off when you talk, for example because the servo daemon has just restarted, the brain switches them on and plays the wake-up move first. `WAKE_ON_TALK=off` turns this off.
- **Never after the emergency stop.** Only **Wake up** or **Motors on** in the app ends an emergency stop. A restart of the brain does not end it; switching the X5 off and on does.
- **A robot you sent to sleep** ignores noises and wakes for a sentence it understood.
- **Moves come first.** While an emotion, a dance or "look left" plays, the antennas and the body follow that move. The live movement takes over again from wherever it ended, and keeps facing the way you turned the robot.
- **Limits:** head offsets at most 13° (16° sideways) and 7 mm, antennas between 12° inwards and 70° outwards, body 14° around where it stands. The servo backend's own limits still apply.
- **Size:** `ALIVE_SIZE` from 0.3 to 1.5. The voice style changes it too: gentle is calmer, playful is livelier.

**The AI moves the robot (0.4).** Groq and the local Qwen can put move tags anywhere in a reply: `[look:left]`, `[look:right]`, `[look:up]`, `[look:down]`, `[look:front]`, `[turn:left]`, `[turn:right]`, `[turn:front]`, `[antennas:up]`, `[antennas:down]`, `[antennas:wiggle]`, `[nod]`, `[shake]`, `[dance]`, `[sleep]`, and emotion tags such as `[surprised]`. The brain runs them in the order they appear, with the same limits as the app's buttons, and never speaks them. `AI_MOVES=off` turns them off. Clear spoken commands ("look left", "dance", "go to sleep") are matched directly, without waiting for the AI.

**Voice styles (0.4):** `normal`, `small`, `cute`, `gentle` and `playful`, chosen in the app or with `VOICE_STYLE`. They use the same Piper voice with a different pitch and speed, a light robot effect, a matching personality, and livelier or calmer movement.

## Online and offline

| `BRAIN_MODE` | What happens |
|---|---|
| `auto` | Groq writes each reply. When it cannot, the local Qwen writes it and the app shows **Offline backup** and the reason. Groq is asked again after a pause: 20 s without internet, the `Retry-After` time after a limit (60 s if Groq gives none), 10 minutes after a refused key or model name. |
| `online` | Groq only. When it cannot answer, the robot says so. |
| `offline` | Never uses the internet. |

- **Models:** `GROQ_MODEL` is `openai/gpt-oss-20b` by default. `openai/gpt-oss-120b` answers better but a little slower. `qwen/qwen3.8-27b` with `GROQ_REASONING_EFFORT=none` skips the thinking step.
- **Limits:** Groq's free plan counts requests per minute and per day for each model. One spoken reply is one request. Your account's limits are on the Limits page of the Groq console.
- **Offline speed**, measured on this X5 with Qwen2.5-3B (Q4_0, 8 threads): 56 ms per token to read and 202 ms per token to write. The first sound came 5.7 to 10 s after the question on 23 December 2026 (4 replies, median 7.9 s). Online replies with Groq took 1.5 to 3.2 s (12 replies, median 2.0 s).
- **Offline answers** are simpler than Groq's.
- **Memory:** the speech models take about 0.5 GB in the brain, and llama-server with Qwen2.5-3B about 1.8 GB more. Turn the desktop off and add the 4 GB swap file (see the [main README](../README.md)).

**Reply time.** Every reply writes one line to the log, such as `Reply timing (Groq): speech to text … s, first words … s, voice … s -> the robot starts talking … s after you stop`. See them with `journalctl -u reachy-brain -f | grep "Reply timing"`. These settings change it:

| Setting | Default | Effect |
|---|---|---|
| `OFFLINE_SILENCE_MS` | 350 | The pause that tells the robot you have finished. Raise it if it answers before you finish. |
| `OFFLINE_THREADS` | 4 | CPU cores for speech recognition and the voice. |
| `FAST_START` | on | The voice starts at the first comma of a reply, not the first full stop. |
| `GROQ_REASONING_EFFORT` | low | The model's thinking step; `none` turns it off on Qwen models. |

## Wake word and the app's buttons

**"Hey Reachy":** with `WAKE_WORD=on`, the robot listens only after it hears its name. A small keyword spotter (sherpa-onnx, 3.3M parameters) runs on the X5's CPU with no internet:
- **Waiting:** the antennas rest, tilted outwards. The microphone goes only to the keyword spotter.
- **"Hey Reachy":** the antennas go up and the phone beeps. Now you can talk, and ask follow-up questions.
- **Back to waiting** after `WAKE_TIMEOUT_S` (20 s) of quiet.

If the model is missing, the robot listens all the time and the app shows why. Tune it with `WAKE_SCORE` and `WAKE_THRESHOLD`.

**Buttons:** the app can switch the brain mode and the voice, and send moves: head, body, antennas, every recorded move, sleep and wake up. Its **EMERGENCY STOP** makes every servo limp at once. The messages are in [PROTOCOL.md](PROTOCOL.md). You can try them from the board, too:

```bash
TOKEN=$(grep '^PHONE_TOKEN=' brain.env | cut -d= -f2-)
curl -s -X POST -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/action?name=wake_up"; echo
curl -s -X POST -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/action?name=head&direction=left"; echo
curl -s -X POST -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/action?name=emergency_stop"; echo
```

The hardware e-stop button in the servo power is still needed: the app's button only works while the X5, the brain and the daemon are running.

## Keeping it safe

- `brain.env` holds your Groq key and phone token. It is readable only by you (`chmod 600`) and listed in `.gitignore`, together with the backups the update installers make. Never commit it.
- Always set `PHONE_TOKEN`. Without it, anyone on your Wi-Fi could use your key through the robot.
- Keep port 8765 on your home network. Never forward it on your router.

## If something goes wrong

Start with `sudo ./robot.sh status` in the main folder: it checks every part and says what to do.

| What you see | What to do |
|---|---|
| App: "The servo board is not answering" | Check the PCA9685's wires and the bus number in `../config/servo_calibration.yaml` ([daemon/README.md](../daemon/README.md)). A loose wire is noticed within a second; push it back and talk to the robot. After changing the bus number: `sudo systemctl restart reachy-daemon`. |
| It talks but does not move | Is the 5 V servo supply on and the red button released? Is the emergency stop on in the app? Then talk to it or press **Wake up**. |
| App: "refused the brain token" | Make the app's Brain token match `PHONE_TOKEN` in `brain.env`. |
| App cannot find the brain | `systemctl status reachy-brain`; the phone and the X5 on the same Wi-Fi; some guest networks stop devices from seeing each other. |
| "Offline backup (Groq limit reached …)" | Groq's limit for that model is used up; the local Qwen answers until the pause ends. |
| "Groq refused the API key" | Run `bash scripts/set_groq_key.sh` again, then `sudo systemctl restart reachy-brain`. |
| "Groq refused the request … check GROQ_MODEL" | The model name is wrong or no longer offered. Use one listed in the Groq console. |
| "My offline brain is not running yet" | `systemctl status llama-server`. |
| Offline models missing | `bash scripts/download_offline_models.sh`; `--check` lists what is missing. |
| The robot is silent | Keep `sherpa-onnx==1.13.8`. Version 2.x dropped the espeak frontend that Piper voices need. |
| The head sways too early or too late | Change `SWAY_LATENCY_MS` (default 150). |

## Files

| File | What it does |
|---|---|
| `reachy_brain/app.py` | Phone link, choosing the brain, wake-up and emergency stop, status endpoints |
| `reachy_brain/offline.py` | One conversation: VAD, speech recognition, the reply (Groq or llama-server), Piper, barge-in |
| `reachy_brain/groq_llm.py` | Groq: request, limits and pauses |
| `reachy_brain/alive.py` | Live movement: breathing, listening, thinking, talking |
| `reachy_brain/voices.py` | Voice styles |
| `reachy_brain/robot.py` | Pollen's daemon: moves, motors, its state, the live link `/ws/sdk` |
| `reachy_brain/sway.py`, `speech_tapper.py` | Head sway in time with the voice; the tapper is Pollen's code (Apache-2.0, unchanged) |
| `reachy_brain/tools.py` | Personality prompt, move and emotion tags, spoken commands |
| `reachy_brain/wake.py` | The "Hey Reachy" wake word |
| `reachy_brain/config.py` | Reads `brain.env` |
| `tools/` | Test the brain without the phone |
| `scripts/` | Setup, key entry, model downloads, llama.cpp build, systemd services |
| `PROTOCOL.md` | Messages between the phone and the X5 |

The tests are in [`../tests`](../tests/README.md).
