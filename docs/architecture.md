# Architecture: Reachy Mini on RDK X5

Version 2.2 · 2 December 2026 · Ansh Pal, with Vishal Bharti

> **This is the Stage 2 plan.** The robot as built, with its interfaces, calibration, safety, known issues and recovery, is described in [technical-guide.md](technical-guide.md); its section 1 lists what changed from this plan. Measured performance is in [benchmark.md](benchmark.md).

This document covers the Stage 2 architecture deliverables:
1. [Data flow](#1-data-flow), from the sensors through AI and decision logic to the actuators.
2. [Voice brain decision logic](#2-voice-brain-decision-logic).
3. [Modules](#3-modules): what each one does, its inputs and outputs, and its failure modes.
4. [Compute and memory allocation](#4-compute-and-memory-allocation) across the BPU, the CPU and two justified off-board services.
5. [ROS 2 node graph](#5-ros-2-node-graph), with topics, services, message types and rates.
6. [Safety, limits and e-stop](#6-safety-limits-and-e-stop).
7. [Ports and security](#7-ports-and-security).

## 1. Data flow

```mermaid
flowchart LR
    subgraph SENS["Sensors"]
        CAM["IMX219 camera<br/>MIPI CSI, 1080p, 30 FPS"]
        IMU["IMU, MPU6050 module<br/>I2C bus 0, 100 Hz"]
        EST["E-stop button<br/>two NC contacts"]
        MIC["Phone mic, Oppo F27<br/>16 kHz PCM over Wi-Fi"]
    end
    subgraph AI["Perception and AI"]
        BODY["mono2d_body_detection<br/>BPU: people, faces, hands"]
        GEST["hand_lmk + hand_gesture<br/>BPU: gestures"]
        IMUN["reachy_imu<br/>CPU: orientation filter"]
        BRAIN["Voice brain<br/>CPU: VAD, SenseVoice,<br/>Qwen2.5-3B, Piper when offline"]
        GEM["Gemini Live<br/>off-board, when online"]
    end
    subgraph DEC["Decision"]
        BEH["reachy_behavior<br/>face choice, IMU fusion,<br/>gestures to moves"]
        SAFE["reachy_safety<br/>limits, watchdogs, e-stop latch"]
    end
    subgraph ACT["Actuation"]
        MOT["reachy_motion_bridge<br/>and Pollen daemon<br/>kinematics, 50 Hz"]
        PCA["PCA9685 and 9 MG90S<br/>6 neck, 1 body yaw, 2 antennas"]
        SPK["Phone speaker<br/>24 kHz PCM over Wi-Fi"]
    end
    CAM --> BODY
    BODY --> GEST
    BODY --> BEH
    GEST --> BEH
    IMU --> IMUN
    IMUN --> BEH
    IMUN --> SAFE
    EST -- "GPIO sense line" --> SAFE
    EST -. "cuts servo power" .-> PCA
    MIC --> BRAIN
    BRAIN <--> GEM
    BRAIN -- "moves, speech sway" --> MOT
    BRAIN -- "reply audio" --> SPK
    BEH -- "head target, moves" --> MOT
    SAFE -- "stop" --> MOT
    SAFE -- "OE pin" --> PCA
    MOT --> PCA
    classDef bpu fill:#e3edfb,stroke:#2f6bd8,color:#0b1b33
    class BODY,GEST bpu
```

How to read the diagram:
- **Shaded boxes** run on the BPU.
- **Lines from sensors** are wires (MIPI, I2C, GPIO).
- **Lines between programs** are ROS 2 topics. The exception is the voice brain, which uses WebSockets to the phone and Gemini, and the daemon's HTTP API for moves.

**Off-board parts.** Only two parts run off the board, and each has a reason:
- **The phone:** the X5 has no echo-cancelled mic. Its own 3.5 mm jack plays sound, but a phone held behind the robot gives far better pickup across a room.
- **Gemini Live:** it gives natural, fast speech and tool calls. The on-board offline brain covers any outage.

## 2. Voice brain decision logic

By default the brain runs in `auto` mode. It uses Gemini Live while the internet and the key work, and switches to the on-board pipeline when they don't. The phone app can also fix it to `online` or `offline`; the choice is saved on the board. Both paths call the same robot tools.

Since brain 0.2, an offline wake word comes first. Until someone says "Hey Reachy", the phone audio goes only to a small keyword spotter (sherpa-onnx, 3.3M parameters, on the CPU). It never reaches Gemini or the offline pipeline.

```mermaid
flowchart TD
    IN["Phone audio<br/>16 kHz, 16-bit mono"] --> WAKE{"Hey Reachy heard?<br/>offline keyword spotter"}
    WAKE -- "not yet" --> WAIT["Waiting: antennas rest,<br/>no audio to either brain"]
    WAKE -- "yes: beep, antennas up,<br/>listen until 20 s of quiet" --> MODE{"Internet and<br/>Gemini reachable?"}
    MODE -- "yes" --> GL["Gemini Live<br/>speech in, speech and tool calls out"]
    MODE -- "no" --> VAD["Silero VAD<br/>waits for 0.5 s of silence"]
    VAD --> ASR["SenseVoice int8<br/>speech to text"]
    ASR --> KW["Keyword matcher<br/>look left, dance, follow me, go to sleep"]
    ASR --> LLM["Qwen2.5-3B via llama-server<br/>streamed reply with an emotion tag"]
    LLM --> SPLIT["Sentence splitter<br/>speaks each sentence as it arrives"]
    SPLIT --> TTS["Piper voice<br/>text to speech"]
    GL --> OUT["Reply audio to the phone<br/>24 kHz, 16-bit mono"]
    TTS --> OUT
    GL --> TOOLS["Robot tools<br/>move_head, play_emotion, dance,<br/>head_tracking, go_to_sleep"]
    KW --> TOOLS
    LLM -- "emotion tag" --> TOOLS
    TOOLS --> DAEMON["Pollen daemon<br/>moves and speech sway"]
```

**Rules**
- **Wake word:** after "Hey Reachy", follow-up questions need no wake word until 20 s pass with nobody speaking. The app's Listen button does the same without the phrase.
- **Barge-in:** if the person talks over the robot for about a quarter of a second, the robot stops and drops the audio it hasn't played yet.
- **While the robot speaks:** the robot's own voice coming back through the mic is ignored.
- **Memory of the conversation:** the last 12 messages are kept. The model's instructions stay in llama.cpp's prompt cache, so each turn only reads the new words.
- **No language model:** if llama-server is not running, the robot says "My offline brain is not running yet" and keyword commands still work.

## 3. Modules

| Module | Responsibility | Inputs | Outputs | Failure mode and response |
|---|---|---|---|---|
| TROS perception | Find people, faces, hands and gestures | Camera frames | Boxes, keypoints, track IDs, gestures | No frames for 1 s: reachy_behavior switches to a slow idle look-around, and `/diagnostics` warns |
| reachy_imu | Measure head tilt and turn | MPU6050 samples over I2C | `/imu/data` with orientation | Read errors or frozen values: the data is marked stale, tracking runs without fusion and the stall check pauses |
| reachy_behavior | Decide where to look and what to do | Detections, gestures, IMU and voice state | Head targets, move requests, speech requests | No face for 5 s: idle look-around. Conflicts are settled by priority: e-stop, then voice moves, then gestures, then tracking |
| Voice brain | Listen, think, speak and call moves | Phone audio; Gemini or the local models | Reply audio, transcript, tool calls to the daemon | Internet lost: switch to the offline models within 15 s. Phone gone: the robot keeps tracking silently. Language model down: keyword commands only |
| reachy_voice_bridge | Connect the brain to ROS 2 | Brain events; `/reachy/voice/say` | `/reachy/voice/state`, `/reachy/voice/transcript` | Brain down: state "offline", retry every 2 s |
| reachy_motion_bridge and Pollen daemon | Turn poses and moves into 9 servo angles at 50 Hz | Head targets, moves, e-stop state | PWM through the PCA9685; `/joint_states` | Daemon silent for 500 ms: the bridge holds the pose and safety sends the sleep pose. Targets beyond the limits are clamped |
| reachy_safety | Keep people and parts safe | E-stop GPIO, IMU, joint commands, SoC temperature | `/reachy/estop`, PCA9685 OE pin, `/diagnostics` | E-stop: outputs off at once, and the robot says it has stopped. Stall (command and IMU differ by more than 10° for 0.5 s): stop, then sleep. SoC above 90 °C: camera slowed to 15 FPS, then sleep |
| llama-server | Run the offline language model | Chat messages over HTTP on 127.0.0.1:8080 | Streamed reply text | Crash or not started: the brain says so out loud, and keyword commands still work |
| Phone app | Ears and mouth | Mic audio; reply audio from the X5 | Mic audio to the X5; sound from its speaker | Wi-Fi drop: reconnects up to 10 times with back-off |

## 4. Compute and memory allocation

The X5 has eight Cortex-A55 CPU cores and a BPU. Detection runs on the BPU. Speech recognition, the voice and the offline language model run on the CPU. The ROS 2 nodes are pinned to cores with `taskset` launch prefixes, and the services with systemd's `CPUAffinity=`.

| Module | Runs on | Processes and threads | Cores | Expected load | Real-time limit |
|---|---|---|---|---|---|
| mipi_cam, hobot_codec, websocket | CPU, with the camera and codec hardware | 3 processes | 0–1 | 10–25 % of two cores | 30 FPS, no dropped frames |
| mono2d_body_detection | BPU; CPU for pre- and post-processing | 1 process | 2–3 | BPU 20–35 %; 30–60 % of one core | ≤ 40 ms per frame |
| hand_lmk and hand_gesture | BPU and CPU | 2 processes | 2–3 | BPU under 10 %; 10–20 % of one core | ≤ 40 ms per frame |
| reachy_behavior | CPU | 1 process | 2–3 | Under 10 % of one core | Head target ≤ 150 ms after the frame |
| reachy_imu, reachy_safety, reachy_motion_bridge | CPU | 3 processes; safety at real-time priority (`chrt -f`) | 4 | Under 20 % of one core | IMU every 10 ms ± 2 ms; safety reacts ≤ 100 ms |
| Pollen daemon and PCA9685 backend | CPU | 1 process, Python 3.12, real-time priority | 4 | 20–40 % of one core | 50 Hz loop, 20 ms deadline |
| Voice brain, online | CPU; Gemini off-board | 1 asyncio process | 5–7 | 5–15 % of one core | Audio every 20–50 ms without gaps |
| Offline VAD, speech recognition and voice | CPU | 2 threads inside the brain | 5–7 | Bursts to two cores | First sound ≤ 5 s after the end of speech |
| llama-server, Qwen2.5-3B Q4_0 | CPU | 1 process; 8 threads when vision is off, 4 threads on cores 4–7 with the full stack | 4–7 | All four cores while writing a reply | 3.6 to 5.0 tokens/s (measured) |
| Gemini Live | Off-board (cloud) | — | — | — | Justified: natural, fast speech and tool calls; the offline brain covers outages |
| Phone | Off-board (Oppo F27) | The app | — | — | Justified: an echo-cancelled mic and a loud speaker |

### Memory budget

Linux on the X5 sees 3.0 GiB of memory. Values marked *measured* come from the board on 2 December 2026. The others are estimates, to be replaced with measurements in the 9 December full-stack test.

| Part | Memory | Source |
|---|---|---|
| Ubuntu and services, desktop off | about 0.3 GiB | measured (2.7 GiB available at idle) |
| llama-server with Qwen2.5-3B Q4_0, 2048-token context | about 2.1 GiB | measured (2.4 GiB used with it loaded) |
| Voice brain with VAD, SenseVoice and Piper | about 0.45 GiB | estimate |
| TROS camera, perception, codec and web view | about 0.45 GiB | estimate |
| Pollen daemon (Python 3.12) | about 0.2 GiB | estimate |
| Five reachy ROS 2 nodes (rclpy) | about 0.2 GiB | estimate |
| **Total with everything loaded** | **about 3.7 GiB** | over the 3.0 GiB available |

Vision and the online brain fit easily, at about 1.6 GiB. Adding the 3B offline model does not fit with everything else running at once. A 4 GB swap file (swappiness 10) absorbs short peaks, but the model must not be pushed into swap, or it slows to a crawl. The plan, with its trigger and fallback, is [risk 4 in the engineering plan](engineering-plan.md#top-five-risks), in this order:
1. **Measure:** run the full stack on 9 December with the 3B loaded, and watch `free -h` and swap activity.
2. **Load on demand:** if memory is short, llama-server starts only when the brain goes offline and stops when it is back online. Keyword commands cover the gap while the model loads.
3. **Smaller model:** if loading on demand is too slow or memory is still short, the offline model drops to Qwen2.5-1.5B Q4_0 (about 1.1 GB) while vision runs.

## 5. ROS 2 node graph

ROS 2 Humble runs through D-Robotics' TogetheROS.Bot (TROS). TROS nodes handle the camera and the BPU models. Five small Python nodes (rclpy) do the robot's own work. One entrypoint, `launch/reachy_demo.launch.py`, starts them all.

```mermaid
flowchart LR
    CAMN(["mipi_cam"])
    BODYN(["mono2d_body_detection"])
    LMKN(["hand_lmk_detection"])
    GESTN(["hand_gesture_detection"])
    WEBN(["hobot_codec + websocket<br/>web view on port 8000"])
    IMUN(["reachy_imu"])
    BEHN(["reachy_behavior"])
    MOTN(["reachy_motion_bridge"])
    SAFEN(["reachy_safety"])
    VOICEN(["reachy_voice_bridge"])
    DAEMON[["Pollen daemon<br/>127.0.0.1:8100"]]
    BRAINP[["Voice brain<br/>127.0.0.1:8765"]]
    CAMN -- "/hbmem_img" --> BODYN
    CAMN -- "/hbmem_img" --> LMKN
    CAMN -- "/hbmem_img" --> WEBN
    BODYN -- "/hobot_mono2d_body_detection" --> LMKN
    BODYN -- "/hobot_mono2d_body_detection" --> BEHN
    BODYN -- "/hobot_mono2d_body_detection" --> WEBN
    LMKN -- "/hobot_hand_lmk_detection" --> GESTN
    GESTN -- "/hobot_hand_gesture_detection" --> BEHN
    IMUN -- "/imu/data" --> BEHN
    IMUN -- "/imu/data" --> SAFEN
    VOICEN -- "/reachy/voice/state" --> BEHN
    BEHN -- "/reachy/voice/say" --> VOICEN
    BEHN -- "/reachy/head_target" --> MOTN
    BEHN -- "/reachy/move_request" --> MOTN
    SAFEN -- "/reachy/estop" --> MOTN
    SAFEN -- "/reachy/estop" --> BEHN
    MOTN -- "/joint_states" --> SAFEN
    MOTN -. "HTTP" .-> DAEMON
    VOICEN -. "WebSocket" .-> BRAINP
```

The TROS topic names are their documented defaults. They are confirmed with `ros2 topic list` when perception is first brought up.

| Node | Package | Subscribes | Publishes or serves | Message types | Rate |
|---|---|---|---|---|---|
| mipi_cam | TROS `hobot_mipi_cam` | IMX219 over MIPI (I2C address 0x10) | Camera frames on `/hbmem_img` (shared memory) | `hbm_img_msgs/HbmMsg1080P` | 30 Hz |
| mono2d_body_detection | TROS | `/hbmem_img` | `/hobot_mono2d_body_detection`: body, head, face and hand boxes, keypoints, track IDs | `ai_msgs/PerceptionTargets` | 30 Hz |
| hand_lmk_detection | TROS | `/hbmem_img`, `/hobot_mono2d_body_detection` | `/hobot_hand_lmk_detection` | `ai_msgs/PerceptionTargets` | 30 Hz |
| hand_gesture_detection | TROS | `/hobot_hand_lmk_detection` | `/hobot_hand_gesture_detection` | `ai_msgs/PerceptionTargets` | 30 Hz |
| hobot_codec and websocket | TROS | Frames and perception results | Web view with overlays at `http://<X5 IP>:8000` | JPEG over WebSocket | 30 Hz |
| reachy_imu | `reachy_imu` | MPU6050 module over I2C bus 0 | `/imu/data` with orientation | `sensor_msgs/Imu` | 100 Hz |
| reachy_behavior | `reachy_behavior` | `/hobot_mono2d_body_detection`, `/hobot_hand_gesture_detection`, `/imu/data`, `/reachy/voice/state`, `/reachy/estop` | `/reachy/head_target`, `/reachy/move_request`, `/reachy/voice/say` | `geometry_msgs/PoseStamped`, `std_msgs/String` | 30 Hz; moves on events |
| reachy_motion_bridge | `reachy_motion_bridge` | `/reachy/head_target`, `/reachy/move_request`, `/reachy/estop` | `/joint_states`; services `/reachy/wake_up`, `/reachy/goto_sleep`, `/reachy/stop`; calls the daemon on 127.0.0.1:8100 | `sensor_msgs/JointState`, `std_srvs/Trigger` | 50 Hz |
| reachy_safety | `reachy_safety` | E-stop GPIO, `/imu/data`, `/joint_states` | `/reachy/estop` (latched), `/diagnostics`; service `/reachy/rearm`; drives the PCA9685 OE pin | `std_msgs/Bool`, `diagnostic_msgs/DiagnosticArray`, `std_srvs/Trigger` | Checks at 100 Hz; diagnostics at 2 Hz |
| reachy_voice_bridge | `reachy_voice_bridge` | Voice brain events on 127.0.0.1:8765, `/reachy/voice/say` | `/reachy/voice/state`, `/reachy/voice/transcript`; service `/reachy/voice/stop` | `std_msgs/String` (JSON), `std_srvs/Trigger` | On events |

**QoS.** Sensor and perception topics are best-effort with a short queue. `/reachy/estop` is reliable and transient-local, so a node that starts late still sees a pressed e-stop. Only standard message types are used, so no custom interface package is needed.

**Camera and IMU timing (sensor fusion).** The tracker has to know where the head was pointing when each frame was taken:
1. Each perception message carries the capture time of its camera frame.
2. reachy_imu timestamps every sample when it reads it and keeps the head's orientation at 100 Hz.
3. reachy_behavior holds the last second of orientations. For each detection, it interpolates the orientation at the frame's capture time.
4. It then adds the face's angle in the image, from the camera calibration. The target stays fixed in the room while the head moves, so the tracker never chases its own motion.

The fixed delay between camera and IMU is measured once with a tap test and stored in `config/fusion.yaml`: tap the head, then compare the IMU spike with the frame where the image jumps. Detections older than 150 ms are dropped. Everything runs on one board, so all timestamps come from the same clock.

## 6. Safety, limits and e-stop

Every motion path ends at two choke points:
- **Pollen's daemon** clamps every target to `config/limits.yaml`.
- **The PCA9685** drives its outputs only while reachy_safety holds them on.

The e-stop depends on neither: it cuts servo power in hardware.

| Limit | Reachy Mini (Pollen) | Clone, starting value | Enforced by |
|---|---|---|---|
| Head pitch and roll | ±40° | ±25°, widened after calibration | Daemon clamp and reachy_safety |
| Body yaw | ±160° | ±80° (the servo's calibrated range in `config/servo_calibration.yaml`) | PCA9685 backend clamp |
| Head yaw against body yaw | At most 65° apart | At most 45° apart | Daemon clamp |
| Antennas | — | ±80°, then inside the printed stops with a 10° margin | Pulse clamp in the backend |
| Servo speed | — | At most 180°/s (an MG90S can manage about 600°/s) | Motion bridge and backend |
| Servo pulse | — | Each servo's range from calibration, hard-clamped | PCA9685 backend |

**E-stop chain**
1. **The button:** a latching 22 mm mushroom e-stop with two normally-closed contacts. Contact 1 sits in the servo supply's + lead, so pressing the button removes servo power at once, whatever the software does. The X5 has its own supply, so it stays on and logs the event.
2. **The sense line:** contact 2 runs to an X5 GPIO with a pull-up, so a press and a broken wire both read as stopped. reachy_safety then latches `/reachy/estop`, sets the PCA9685 OE pin high (outputs off), stops moves and has the brain say that it has stopped.
3. **Soft stops,** which keep power on: a palm gesture, `ros2 service call /reachy/stop std_srvs/srv/Trigger`, or the phone app's **EMERGENCY STOP** button. That button works today, since brain 0.2: it switches the daemon's motors off, which makes every servo limp at once and cancels any running move. The brain then refuses all moves until **Wake up** is pressed. It needs the X5, the brain and the daemon to be running, so it adds to the hardware button and does not replace it.
4. **Re-arm:** release the button, then call `/reachy/rearm` or say "wake up". reachy_safety checks that the IMU is still and level, then enables OE, and the bridge plays `wake_up` slowly.

**Watchdogs**
- **Motion bridge:** it needs a head target or a heartbeat every 200 ms; otherwise it holds the pose.
- **Daemon:** it must answer within 500 ms; otherwise safety sends the sleep pose and turns OE off.
- **Stall check:** commanded pitch and roll are compared against the IMU. More than 10° apart for 0.5 s means a jammed or weak servo, so motion stops.
- **Tip-over:** if the IMU tilts more than 30° from upright, the outputs go off.
- **Heat:**
  - 85 °C: a warning.
  - 90 °C: the camera slows to 15 FPS.
  - 95 °C: the sleep pose and a stop.

**Start-up and shutdown**
- **Start-up:** a pull-up holds OE high, so the servos stay limp until reachy_safety arms them. Pollen's daemon starts with wake-up turned off, and the bridge wakes the robot only after arming.
- **Shutdown** (Ctrl-C or `systemctl stop`): `goto_sleep` (about 2 s), then OE high and the PCA9685 put to sleep, then the nodes exit. The PCA9685 keeps repeating its last pulses on its own, so shutdown must stop it explicitly.

## 7. Ports and security

| Program | Port | Reachable from |
|---|---|---|
| Voice brain | 8765 | Home Wi-Fi only, with the phone token; never port-forwarded |
| TROS web view | 8000 | Home Wi-Fi; started for demos only, since it shows the camera |
| Pollen daemon | 8100 | The board only (127.0.0.1) |
| llama-server | 8080 | The board only (127.0.0.1) |

- **Secrets stay on the board.** The Gemini API key and the phone token live only in `brain.env` (permissions 600). That file is never committed, and the key is never placed in the phone app.
- **Screenshots and the repository** never show a Wi-Fi password, token, key or device serial.
