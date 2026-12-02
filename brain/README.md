# Reachy X5 brain

The voice brain of the Reachy Mini clone, running on the **RDK X5**. The phone only lends its ears and mouth: it streams its echo-cancelled microphone to the X5 over Wi-Fi and plays back what the X5 sends.

```
 Oppo F27 ("Reachy X5" app)                RDK X5 (this service, port 8765)
  microphone, echo-cancelled ── Wi-Fi ──►  brain ─► online:  Gemini Live
  loudspeaker               ◄── Wi-Fi ───        ─► offline: Silero VAD → SenseVoice → Qwen2.5-3B → Piper
                                                 ─► Pollen's daemon: moves, emotions, head sway
```

- **Online brain:** Gemini Live, with the same personality, tools and emotions as the real Reachy Mini app. The API key lives only on the X5.
- **Offline brain:** everything on the X5, with no internet. It is slower and simpler, but the robot keeps talking and moving.
- **Auto mode (default):** online when the internet works, offline when it doesn't, and back to online when the internet returns. The app can also fix it to **Online** or **Offline** (saved in `brain.env`).
- **Wake word (0.2):** with `WAKE_WORD=on`, the robot listens only after "Hey Reachy". See below.
- **Head sway:** the robot's voice passes through the X5, so it runs Pollen's own speech-sway code on it. Each 50 ms of voice becomes a small head movement, sent to the daemon in time with the phone's speaker.

## What you need

- RDK X5 with Ubuntu 22.04 (RDK OS). It already has Python 3.10, which is enough.
- Internet for the setup, and for the online brain.
- About 3 GB of free disk space for the offline models.

## Install (one time)

1. **Clone this repository on the X5** as `sunrise`: `git clone https://github.com/vishal7439/reachy-mini-rdkx5 ~/reachy-mini-rdkx5`. The brain is in `~/reachy-mini-rdkx5/brain`, which is the path the service files expect.
2. **Install the Python environment:**
   ```bash
   cd ~/reachy-mini-rdkx5/brain
   bash scripts/setup.sh
   ```
3. **Fill in `brain.env`** with `nano brain.env`:
   - `GEMINI_API_KEY`: your key from Google AI Studio.
   - `PHONE_TOKEN`: a random password, which the phone app must also use. Make one with `python3 -c "import secrets; print(secrets.token_urlsafe(16))"`.
4. **Download the offline models** (about 2.6 GB, most of it the Qwen2.5-3B language model) and the wake word model (17 MB):
   ```bash
   bash scripts/download_offline_models.sh
   bash scripts/download_wake_word.sh
   ```
5. **Build llama.cpp** for the offline language model (10 to 20 minutes):
   ```bash
   bash scripts/install_llama_cpp.sh
   ```

If you only want the online brain, skip steps 4 and 5 and set `BRAIN_MODE=online`.

## Run it

Try it by hand first, with two terminals:

```bash
# terminal 1: the offline language model
~/llama.cpp/build/bin/llama-server -m ~/reachy-mini-rdkx5/brain/models/Qwen2.5-3B-Instruct-Q4_0.gguf --host 127.0.0.1 --port 8080 -c 2048 -b 256 -ub 256 -t 8 -np 1

# terminal 2: the brain
cd ~/reachy-mini-rdkx5/brain
venv/bin/python -m reachy_brain
```

Then check it without the phone. The robot says hello, and its voice is saved to `greeting.wav`:

```bash
venv/bin/python tools/check_brain.py --token YOUR_PHONE_TOKEN
```

To start everything at boot, use the three service files: the robot daemon (see `../daemon/README.md`), llama-server and the brain. Edit the paths first if your user is not `sunrise`.

```bash
sudo cp scripts/reachy-daemon.service scripts/llama-server.service scripts/reachy-brain.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now reachy-daemon llama-server reachy-brain
journalctl -u reachy-brain -f      # live log
```

## Connect the phone

In the app's **Settings**:
1. Turn on **Use the RDK X5 as the brain**.
2. Set **Robot IP** to the X5's address (`hostname -I` shows it).
3. Set **Brain port** to 8765.
4. Set **Brain token** to your `PHONE_TOKEN`.

Then press **Start talking**. The status line shows **Online** or **Offline**.

## Online and offline

With `BRAIN_MODE=auto`:
- If there is no internet when you press Start, the offline brain answers.
- If the internet drops mid-conversation, the brain notices within about 15 seconds and switches to offline. The app shows why.
- Every 20 seconds (`NET_CHECK_SECONDS`) it checks the internet again. It switches back to Gemini once nobody has spoken for 5 seconds, so it doesn't cut you off.
- A bad API key or an unknown model name also falls back to offline. The app shows the error.

**What to expect offline:**
- **Speed:** measured on this X5 with Qwen2.5-3B (Q4_0, 8 threads): 56 ms per token to read and 202 ms per token to write (5 tokens a second). The first sound comes 6 to 10 seconds after you stop talking, and one test through the app took 15 s. Bringing this under 5 s is the next job. Qwen2.5-0.5B is about four times faster but answers much worse.
- **Answers:** simpler than Gemini's. It cannot search the web, and it only knows the conversation so far.
- **Moves:** a small model cannot call tools reliably. Instead, it starts each answer with an emotion tag, which plays the matching emotion move. Clear spoken commands ("look left", "dance", "follow me", "go to sleep") are matched directly.
- **Language:** English by default (`ASR_LANGUAGE=en`). SenseVoice also understands Chinese, Japanese, Korean and Cantonese.

**Memory:** the offline speech models take about 0.5 GB in the brain, and llama-server with Qwen2.5-3B about 2.1 GB more. With the robot daemon also running, about 800 MiB stays free out of the 3.0 GiB Linux sees, so the desktop is turned off and a 4 GB swap file is added (see the main README).

## The robot body

The brain talks to Pollen's Reachy Mini daemon at `DAEMON_URL` (`http://127.0.0.1:8100` on this robot). Because the phone talks only to the brain, the daemon stays private on the board (`--fastapi-host 127.0.0.1`).

- Emotions and dances come from Pollen's Hugging Face dataset. The X5 needs internet once to download it (175 files); after that they play offline from the cache.
- Until the daemon runs, the app shows the robot as not connected. Gemini is told that nothing moved.
- Pollen's daemon needs Python 3.11 or newer, but the X5 has 3.10. So the daemon has its own Python 3.12 (through uv) and the PCA9685 servo backend in `../daemon/`. The brain stays on 3.10.

## Wake word and the app's buttons (version 0.2)

**"Hey Reachy":** with `WAKE_WORD=on` in `brain.env`, the robot listens only after it hears its name. A small keyword spotter (sherpa-onnx, 3.3M parameters) runs on the X5's CPU with no internet. It works the same way in online and offline mode:
- **Waiting:** the antennas rest, tilted outwards. The microphone goes only to the keyword spotter, never to Gemini or the offline brain.
- **"Hey Reachy":** the antennas go up and the phone beeps. Now you can talk, and ask follow-up questions.
- **Back to waiting:** after `WAKE_TIMEOUT_S` (20 s) of quiet, it waits for its name again.

Download the model once with `bash scripts/download_wake_word.sh`. If the model is missing, the robot listens all the time, as before, and the app shows why. Tune it with `WAKE_SCORE` and `WAKE_THRESHOLD` (see `brain.env.example`).

**Buttons:** the 0.2 app can connect without talking, switch the brain mode, and send moves: head, body, antennas, every recorded move, sleep and wake up. It also has an **emergency stop** that makes every servo limp at once. After an emergency stop, the robot refuses all moves until you press **Wake up**. The messages are in `PROTOCOL.md`. You can try them from the board, too:

```bash
TOKEN=$(grep '^PHONE_TOKEN=' brain.env | cut -d= -f2-)
curl -s -X POST -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/action?name=head&direction=left"; echo
curl -s -X POST -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/action?name=emergency_stop"; echo
```

The hardware e-stop button on the servo power is still needed: the app's button only works while the X5, the brain and the daemon are running.

## Keeping it safe

- `brain.env` holds your Gemini key. `scripts/setup.sh` makes it readable only by you (`chmod 600`). Never commit it to GitHub.
- Set `PHONE_TOKEN`. Without it, anyone on your Wi-Fi could talk through your key.
- Keep port 8765 on your home network. Never forward it on your router.

## If something goes wrong

| What you see | What to do |
|---|---|
| App: "wrong or missing token" | Make the app's Brain token match `PHONE_TOKEN` in `brain.env`. |
| App cannot reach the brain | Is the brain running (`systemctl status reachy-brain`)? Same Wi-Fi? Is port 8765 blocked by a firewall? |
| "API key not valid" | Check `GEMINI_API_KEY` in `brain.env`, then `sudo systemctl restart reachy-brain`. |
| Offline: "My offline brain is not running yet" | Start llama-server (`systemctl status llama-server`). |
| Offline models missing | Run `bash scripts/download_offline_models.sh`. `venv/bin/python -m reachy_brain --check` lists what is missing. |
| Offline voice is silent | Keep `sherpa-onnx==1.13.8`. Version 2.x dropped the espeak frontend that Piper voices need. |
| The head sways too early or too late | Change `SWAY_LATENCY_MS` (default 150). |

## Files

| File | What it does |
|---|---|
| `reachy_brain/app.py` | Phone link, choosing online or offline, routing audio, status endpoints. |
| `reachy_brain/gemini.py` | Gemini Live client (session resumption, reconnects, tool calls). |
| `reachy_brain/offline.py` | Offline brain: VAD, speech recognition, llama-server, Piper, barge-in. |
| `reachy_brain/robot.py` | Pollen daemon REST calls, tools, head sway over `/ws/sdk`. |
| `reachy_brain/sway.py` | Times the head sway to the phone's playback. |
| `reachy_brain/speech_tapper.py` | Pollen's speech-to-sway code (Apache-2.0, unchanged). |
| `reachy_brain/tools.py` | Personality prompt, tools, emotion mapping, offline command rules. |
| `reachy_brain/config.py` | Reads `brain.env`. |
| `reachy_brain/wake.py` | The "Hey Reachy" wake word (offline keyword spotter). |
| `tools/check_brain.py` | Test the brain without the phone. |
| `scripts/` | Setup, model download, llama.cpp build, systemd services. |
| `PROTOCOL.md` | Messages between the phone and the X5. |
