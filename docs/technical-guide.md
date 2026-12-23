# Technical guide: Reachy Mini on RDK X5, as built

Version 4.0 · 23 December 2026 · Ansh Pal, with Vishal Bharti

This guide describes the robot as it is built and running for Stage 3 of the D-Robotics Robotics Dream Keeper Challenge 2026 Winter. The Stage 2 plan is in [architecture.md](architecture.md); [section 1](#1-what-changed-since-the-stage-2-plan) lists what changed and why.

Contents:
1. [What changed since the Stage 2 plan](#1-what-changed-since-the-stage-2-plan)
2. [Architecture](#2-architecture): hardware, software, data flow and the two workloads
3. [Interfaces](#3-interfaces): ROS 2, HTTP and WebSocket, hardware, configuration files
4. [Quick start](#4-quick-start): start, check, stop and shut down
5. [Calibration](#5-calibration)
6. [Safety](#6-safety)
7. [Timing and sensor fusion](#7-timing-and-sensor-fusion)
8. [Performance](#8-performance)
9. [Known issues](#9-known-issues)
10. [Recovery](#10-recovery)

## 1. What changed since the Stage 2 plan

| Area | Stage 2 plan | As built (23 December 2026) | Why |
|---|---|---|---|
| Person detection | `mono2d_body_detection`, plus hand gestures | YOLOv8n through TROS `dnn_node_example`, `person` class only | Shipped with RDK OS, proven in Stage 1, and measured at 30 FPS with 6–7 ms on the BPU. Gestures were not built. |
| Online brain | Gemini Live, speech in and speech out | Groq (`openai/gpt-oss-20b`) writes the reply as text. Speech recognition and the voice run on the X5 in every mode. | The free Gemini quota ran out during tests. Now only text leaves the board, and the online and offline modes share one speech pipeline. |
| Movement in a conversation | Speech sway and emotions | All nine servos also move while you talk, while the robot thinks and while it answers, and the AI adds its own moves | A robot that sits still while it listens feels switched off. |
| Robot's ROS 2 nodes | Five packages built with `colcon` | Four plain Python (`rclpy`) nodes run with `python3`, in [`ros2/`](../ros2/README.md) | The board has no `colcon`; plain scripts install by copying one folder. |
| Who drives the servos | A motion bridge node | Pollen's daemon is the only program that drives the servos. ROS 2 sends it head targets. | One owner for the servos, so ROS 2 and the voice brain can never fight over them. |
| Safety | A `reachy_safety` node with a GPIO sense line and the PCA9685 OE pin | A hardware e-stop button in the servo 5 V supply, software stops (app button, ROS 2 service), and checks in the servo backend and the brain ([section 6](#6-safety)) | The button cuts power whatever the software does. The GPIO sense line is not wired ([known issue 4](#9-known-issues)). |
| Core pinning | `taskset` and `CPUAffinity=` | Not used | The Linux scheduler was enough: 30 FPS with a conversation running, at 36 % of the CPU. |
| Cameras | One IMX219 | Mounts for two IMX219 boards behind the eyes; **one** fitted and used | One camera is enough for tracking. |
| Camera stream for tracking | 1080p | 480 × 272 NV12 at 30 FPS | Lighter for the CPU. The model scales every frame to 640 × 640 anyway. |
| Sensor fusion | IMU orientation interpolated at each frame | Frame timestamps, an IMU motion gate, and the head pose at capture time ([section 7](#7-timing-and-sensor-fusion)) | Simpler, and it works with servos that have no position feedback. |
| Mechanical | MG90S version of the printed parts | The same, with four parts redesigned during assembly ([section 2.1](#21-hardware)) | A loose neck joint, the new cameras, the X5 inside the head, weak antenna-servo towers, and smaller bearing balls. |
| Phone app | Type in the X5's address | The app finds the robot on the Wi-Fi, connects and starts talking by itself | Switching the robot on is enough. |

## 2. Architecture

### 2.1 Hardware

```mermaid
flowchart LR
    PSU["5 V 6 A servo supply"] --> EST["Hardware e-stop button<br/>in the + lead"]
    EST --> PCA["PCA9685<br/>I2C bus 5, 0x40, 50 Hz"]
    PCA --> SERVOS["9 × MG90S<br/>6 neck, 1 body, 2 antennas"]
    USBC["5 V 5 A USB-C supply"] --> X5["RDK X5, 4 GB<br/>RDK OS 3.5.0"]
    X5 -- "I2C bus 5, pins 3 and 5" --> PCA
    X5 -- "I2C bus 0, pins 27 and 28" --> IMU["IMU, GY-521 module<br/>MPU-6500 family, 0x68"]
    CAM["IMX219 camera<br/>behind one eye"] -- "MIPI CSI" --> X5
    X5 -- "3.5 mm jack" --> SPK["Earphones or speaker"]
    X5 <-->|"home Wi-Fi"| PHONE["Phone with the app<br/>mic and speaker"]
    PSU -.-|"common ground"| X5
```

| Part | Interface | Address or channel | Notes |
|---|---|---|---|
| RDK X5, 4 GB | — | — | Linux sees 3.0 GiB. In its official case, lying flat in the head. |
| IMX219 camera | MIPI CSI | — | One fitted. Streams 480 × 272 NV12 at 30 FPS for tracking. |
| PCA9685 servo driver | I2C bus 5, pins 3 (SDA) and 5 (SCL) | 0x40 (also answers at 0x70, its all-call address) | 50 Hz PWM. Logic power 3.3 V from pin 1. Channel map in [section 3.3](#33-hardware-interfaces). |
| 9 × MG90S servos | PWM from the PCA9685 | Channels 0–8 | No position feedback. |
| IMU (GY-521 module) | I2C bus 0, pins 27 (SDA) and 28 (SCL) | 0x68 | Its chip reports `WHO_AM_I` 0x74: an MPU-6500-family part with MPU6050 registers. Read at about 90–100 Hz. |
| Servo power | 5 V 6 A supply, through the e-stop button | — | Separate from the X5's supply; grounds joined. |
| Phone (Oppo F27) | Wi-Fi to port 8765 | — | The robot's echo-cancelled mic and its speaker for conversations. |

**Printed parts.** The parts are this project's MG90S version of the Reachy Mini, made to the joint positions and outer shape of Pollen's open robot model, so the head moves the same way. The files are in [`hardware/`](../hardware/README.md). Four parts were redesigned during assembly:

| Part | Problem | Change |
|---|---|---|
| `07_neck_plate` v2 | The back ball seat was a separate, loose piece. | The seat is joined to the plate by a collar around the cable hole, and the two Ø4.9 mm ball seats are re-cut. The cable hole stays clear. |
| `14_head_chassis` v2 | It held D-Robotics' stereo camera, and its antenna-servo towers were weak at the base. | Mounts for an IMX219 board behind each eye (two M2 standoffs 18 mm apart, a lens window); a flat, low tray for the X5 in its official case, with screwdriver holes; stronger tower feet. |
| `02_turntable` v2 | The body bearing groove was sized for 6 mm balls. | The groove is re-cut for printed 3 mm balls on the same Ø92 mm circle (about 95 balls). |
| `01_foot` v2 | The same groove in the foot: a 3 mm ball disappears in it, so the plates rub. | A matching groove for 3 mm balls. This file was added on 23 December and is not printed yet. |

### 2.2 Software

```mermaid
flowchart LR
    subgraph PHONE["Phone"]
        APP["Reachy X5 app 0.3"]
    end
    subgraph CLOUD["Cloud"]
        GROQ["Groq<br/>gpt-oss-20b, text only"]
    end
    subgraph X5["RDK X5"]
        BRAIN["reachy-brain 0.5<br/>port 8765, home Wi-Fi"]
        LLAMA["llama-server<br/>Qwen2.5-3B, 127.0.0.1:8080"]
        DAEMON["reachy-daemon<br/>Pollen reachy_mini 1.15.1<br/>127.0.0.1:8100"]
        subgraph ROS["ROS 2 layer, started on demand"]
            CAMN(["mipi_cam"])
            YOLO(["dnn_node_example<br/>YOLOv8n on the BPU"])
            WEB(["hobot_codec + websocket<br/>web view, port 8000"])
            TRK(["person_tracker"])
            IMUN(["imu_node"])
            RB(["reachy_bridge"])
            BB(["brain_bridge"])
        end
    end
    APP <-->|"WebSocket /phone: audio, status, buttons"| BRAIN
    BRAIN <-->|"text, when online"| GROQ
    BRAIN -- "text, as backup" --> LLAMA
    BRAIN -- "moves and live movement" --> DAEMON
    CAMN --> YOLO
    CAMN --> WEB
    YOLO -- "/hobot_dnn_detection" --> TRK
    IMUN -- "/reachy/imu" --> TRK
    BB -- "/reachy/estop, /reachy/talking" --> TRK
    RB -- "/reachy/joint_states, head_offset, control_mode, move_running" --> TRK
    TRK -- "/reachy/head_target" --> RB
    RB -- "HTTP set_target, 15 Hz" --> DAEMON
    BB -. "GET /status, 2 Hz" .-> BRAIN
    DAEMON -- "I2C bus 5" --> PCA["PCA9685 and 9 servos"]
```

| Program | Started by | Runs on | Listens on | Job |
|---|---|---|---|---|
| `reachy-daemon` | systemd, at boot | CPU (Python 3.12) | 127.0.0.1:8100 | Pollen's daemon with this project's PCA9685 backend: kinematics, moves, emotions, dances, motors on and off |
| `llama-server` | systemd, at boot | CPU, 8 threads | 127.0.0.1:8080 | The offline language model, Qwen2.5-3B-Instruct Q4_0 |
| `reachy-brain` | systemd, at boot | CPU (Python 3.10) | 0.0.0.0:8765, phone token required | Voice brain 0.5: speech recognition, replies from Groq or the local model, the voice, the live movement, the app's buttons |
| ROS 2 layer | `./robot.sh start tracking` | BPU for YOLOv8n, CPU for the rest | Web view on port 8000 | Camera, detection, IMU, head tracking, robot state on ROS 2 topics |
| Phone app | The user | Android | — | Mic, speaker, transcript, voice picker, Controls tab with the emergency stop |

### 2.3 Data flow

**From a camera frame to the servos**

1. **Capture:** `mipi_cam` takes a 480 × 272 frame 30 times a second and stamps it with the wall-clock time of capture.
2. **Detect:** `dnn_node_example` scales it to 640 × 640 and runs YOLOv8n on the BPU (6–7 ms). It publishes the boxes on `/hobot_dnn_detection`, stamped with the frame's capture time and carrying its own stage timings.
3. **Choose and aim:** `person_tracker` picks the largest confident person (confidence ≥ 0.5) and aims at a point 18 % down from the top of the box, near the face. It turns that point into yaw and pitch angles using the camera's field of view.
4. **Fuse:** it skips frames taken while the head was turning fast (IMU), and adds the angles to the head pose at the moment the frame was taken ([section 7](#7-timing-and-sensor-fusion)).
5. **Command:** at 15 Hz it moves its goal towards the person, limited to 60°/s and to the tracking range, and publishes `/reachy/head_target`.
6. **Drive:** `reachy_bridge` sends the target to the daemon (`POST /api/move/set_target`). The daemon solves the Stewart-platform kinematics, and the PCA9685 backend sends the pulses, clamped and limited to 180°/s.

Measured on 11 December: a detection reaches the tracker **51 ms** (median) after its frame was captured.

**From your voice to an answer**

1. **Listen:** the phone streams its echo-cancelled mic to the brain. Silero VAD finds the start and the end of a sentence (350 ms of quiet), and SenseVoice turns it into text on the CPU.
2. **Act at once:** clear commands such as "look left" or "dance" start their move without waiting for a language model.
3. **Reply:** the text goes to Groq when online, or to Qwen2.5-3B on the board. The answer can hold emotion and move tags such as `[happy]`, `[look:left]` or `[nod]`.
4. **Speak and move:** Piper speaks from the first comma on, in the chosen voice style. The brain runs the tags in order and moves the head, antennas and body with its own voice.

### 2.4 Two workloads at once

| Workload | What runs | Where |
|---|---|---|
| 1. Vision and head control | Camera, YOLOv8n, tracker, bridge, daemon | BPU for detection, CPU for the rest |
| 2. Conversation | Silero VAD, SenseVoice, Groq or Qwen2.5-3B, Piper, live movement | CPU, and Groq for the text when online |

They run as separate processes and meet only at the daemon. The tracker sets where the head points, and the brain adds its nods, tilts and speech sway on top. When the brain plays a move (an emotion, a dance, wake-up or sleep), the tracker pauses until the move ends. [Benchmark](benchmark.md) part 3 measured both together: detection stayed at 30.4 FPS with 36 % of the CPU in use.

## 3. Interfaces

### 3.1 ROS 2 topics and services

All of them use standard message types, so no custom interface package is needed.

| Name | Type | From → to | Rate |
|---|---|---|---|
| `/hobot_dnn_detection` | `ai_msgs/PerceptionTargets` | YOLOv8n → tracker | 30 Hz |
| `/reachy/head_target` | `geometry_msgs/Vector3Stamped` (rad: x roll, y pitch, z yaw) | tracker → bridge | 15 Hz while tracking |
| `/reachy/joint_states` | `sensor_msgs/JointState` | bridge → all | 10 Hz |
| `/reachy/head_offset` | `geometry_msgs/Vector3Stamped` (rad: x roll, y pitch, z yaw) | bridge → tracker: what the voice brain adds to the head target | 10 Hz |
| `/reachy/control_mode` | `std_msgs/String` (`enabled`, `disabled`, `offline`) | bridge → tracker | 1 Hz and on every change |
| `/reachy/move_running` | `std_msgs/Bool` | bridge → tracker | 10 Hz |
| `/reachy/imu` | `sensor_msgs/Imu` | IMU → tracker | about 90–100 Hz |
| `/reachy/head_tilt` | `geometry_msgs/Vector3Stamped` (rad: x roll, y pitch) | IMU → tracker | about 90–100 Hz |
| `/reachy/brain_status` | `std_msgs/String` (JSON, the brain's `/status`) | brain bridge → all | 2 Hz |
| `/reachy/talking`, `/reachy/estop` | `std_msgs/Bool` | brain bridge → tracker | 2 Hz |
| `/reachy/tracking_status` | `std_msgs/String` (JSON: state, reason, angles, detections per second) | tracker → you | 2 Hz |
| `/reachy/emergency_stop` | service `std_srvs/Trigger` | you → bridge | Servos limp, and the brain's e-stop goes on |
| `/reachy/tracking/enable` | service `std_srvs/SetBool` | you → tracker | Tracking on or off |

Sensor topics use best-effort QoS; the rest use the default reliable QoS.

### 3.2 HTTP and WebSocket

**Voice brain, port 8765** (home Wi-Fi only). Every request needs the phone token, as `Authorization: Bearer <token>` or `?token=`. The full protocol is in [brain/PROTOCOL.md](../brain/PROTOCOL.md).

| Request | Use |
|---|---|
| `GET /status` | Brain and robot state: `brain`, `brain_mode`, `voice_style`, `talking`, `robot`, `robot_error`, `motors`, `asleep`, `estop`, `error` and more |
| `GET /mode`, `POST /mode?mode=auto` | Read or set `auto`, `online` or `offline`; saved in `brain.env` |
| `GET /voice`, `POST /voice?style=cute` | Read or set the voice style; saved in `brain.env` |
| `POST /action?name=…` | The app's buttons: `emergency_stop`, `wake_up`, `motors_on`, `sleep`, `stop`, `head`, `body`, `antennas`, `play_emotion`, `dance` and more |
| `GET /moves` | Every recorded move the robot can play |
| WebSocket `/phone` | Mic audio in (16 kHz PCM), voice out (24 kHz PCM), status, transcripts and buttons |

**Servo daemon, 127.0.0.1:8100** (the board only). The parts this project uses:

| Request | Used by | Use |
|---|---|---|
| `POST /api/move/set_target` | `reachy_bridge` | Head pose `{"target_head_pose": {x, y, z, roll, pitch, yaw}}` in metres and radians. Answers `"ignored"` while a move is playing. |
| `GET /api/state/full` | `reachy_bridge` | Control mode, target and present head pose, body yaw, antenna positions |
| `GET /api/move/running` | `reachy_bridge`, brain | Whether a move is playing |
| `POST /api/motors/set_mode/{enabled,disabled}` | Brain, `reachy_bridge` | Motors on, or every servo limp. HTTP 409 with the reason when the servo board does not answer. |
| `POST /api/move/play/wake_up`, `goto_sleep`, `recorded-move-dataset/…` | Brain | Pollen's moves, emotions and dances |
| `POST /api/move/goto` | Brain | Smooth moves to a pose |
| WebSocket `/ws/sdk` | Brain | Live movement: head offsets (`set_speech_offsets`), antennas and body (`set_full_target`). The daemon sends back its joint positions and its state. |
| `GET /api/daemon/status` | Brain, `robot.sh` | Whether the daemon runs, its motor mode, and the error when it cannot reach the servo board |

The daemon refuses WebSocket and POST requests that carry a browser `Origin` header it does not trust (HTTP 403). The bridge and the brain send no `Origin` header.

**Other ports:** `llama-server` on 127.0.0.1:8080 (OpenAI-style chat API, used only by the brain) and the TROS web view on port 8000 (camera with boxes, only while the ROS 2 layer runs).

### 3.3 Hardware interfaces

| Signal | X5 side | Device |
|---|---|---|
| I2C bus 5 | `/dev/i2c-5`, header pins 3 (SDA) and 5 (SCL) | PCA9685 at 0x40 |
| I2C bus 0 | `/dev/i2c-0`, header pins 27 (SDA) and 28 (SCL) | IMU at 0x68 |
| MIPI CSI | Camera port | IMX219 |
| 3.5 mm jack | ES8326 codec | Earphones or speaker |

Both modules run on 3.3 V. The X5's signal pins must never see 5 V, so nothing on the I2C side goes to pins 2 or 4.

| PCA9685 channel | Joint |
|---|---|
| 0 | Body rotation |
| 1–6 | Neck (Stewart platform) servos 1–6 |
| 7 | Right antenna |
| 8 | Left antenna |

### 3.4 Configuration files

| File | Holds | Notes |
|---|---|---|
| `config/servo_calibration.yaml` | I2C bus and address, and per servo: channel, centre pulse, direction, zero angle, limits | Restart the daemon after a change |
| `brain/brain.env` | Brain settings, the Groq API key and the phone token | Permissions 600; never committed, never shown |
| `ros2/config/reachy_ros.yaml` | Every ROS 2 node's parameters: rates, limits, tracker tuning, IMU bus and axes | Decimal numbers must keep their `.0` |
| `ros2/run/config/` | D-Robotics' YOLO configs, copied on the first start | `yolov8workconfig.json` is used |
| `brain/scripts/*.service` | The three systemd services | Paths assume `/home/sunrise/reachy-mini-rdkx5` |

### 3.5 Conventions

- **Angles:** yaw positive turns left and pitch positive looks down, as in Pollen's daemon.
- **Units:** radians on ROS 2 topics and in the daemon's API; degrees in the YAML files, the app and the tracker's status.
- **Time:** every ROS 2 stamp is wall-clock time on the X5, so the camera, the IMU and the tracker share one clock.

## 4. Quick start

**Power on**
1. Plug in the X5. The daemon, `llama-server` and the brain start by themselves; the servos stay limp.
2. Switch on the servo supply, with the e-stop button released.
3. Open the phone app. It finds the robot, connects, and the robot wakes up and says hello. The first time, it asks for your phone token.

**One command for everything else** (in the repository's main folder, as root):

| Command | What it does |
|---|---|
| `./robot.sh status` | Checks every part and prints one line for each; nothing moves |
| `./robot.sh start` | Starts the three services and waits until they are ready |
| `./robot.sh start tracking` | The same, plus the camera, YOLOv8n on the BPU and head tracking |
| `./robot.sh stop` | Tracking off, the robot goes to sleep, then its servos go limp |
| `./robot.sh off` | Stop, then all services off, before you unplug it |
| `./robot.sh recover` | Everything off and on again in the right order |

**Talk:** just talk to it, or say "Hey Reachy" first when the wake word is on. **Watch:** open `http://<X5 IP>:8000` for the camera with the boxes while tracking runs.

**Stop**

| To | Do |
|---|---|
| Stop the servos now, whatever the software does | Press the **hardware e-stop button** |
| Make every servo limp and cancel moves | The app's red **EMERGENCY STOP**, or `ros2 service call /reachy/emergency_stop std_srvs/srv/Trigger` |
| Stop head tracking only | `ros2 service call /reachy/tracking/enable std_srvs/srv/SetBool "{data: false}"` |
| Stop the ROS 2 layer only | `./ros2/stop_tracking.sh`. The head stays where it is. |

**Shut down:** `./robot.sh off`, switch off the servo supply, then `poweroff`.

## 5. Calibration

### 5.1 Servos

`config/servo_calibration.yaml` maps each joint angle to a pulse:

- `servo_deg = direction × (joint_deg − zero_deg)`, clamped to `[min_deg, max_deg]`
- `pulse_us = center_us + servo_deg × 11.11` (an MG90S moves about 90° per 1000 µs)

`zero_deg` is each joint's angle in Pollen's neutral pose: ±35.9° for the neck servos and 0° for the rest. In that pose every servo sits at its centre pulse, so the horns are fitted while the servos hold centre. `direction` and `center_us` are tuned per servo during assembly.

On the assembled robot, check calibration only with whole-robot moves (`wake_up`, the app's Head and Antenna buttons). Do not sweep single neck servos: the six neck servos share one platform and would push against each other.

### 5.2 Camera and tracker

All in `ros2/config/reachy_ros.yaml`, section `person_tracker`:

| Setting | Value | How to check |
|---|---|---|
| `flip_x`, `flip_y` | `false`, `false` | Checked on 11 December: the head turns towards you and looks up and down the right way. If the camera board is ever mounted the other way up, flip the axis that goes wrong. |
| `image_width`, `image_height` | 480, 272 | Checked on 11 December: box coordinates stay inside 480 × 272. |
| `hfov_deg`, `vfov_deg` | 40.0, 24.0 | Stand at the edge of the image. The head should end up pointing at you in one smooth move: too small a value makes it move too little, too large makes it overshoot. |
| `head_fraction` | 0.18 | Where to aim, as a share of the box height from its top. 0.18 lands near the face of a standing or sitting person. |
| `gain`, `deadband_deg` | 0.5, 1.5 | Lower the gain if the head hunts back and forth; raise the deadband if it twitches while you stand still. |
| `min_confidence` | 0.5 | Raise it if the head chases things that are not people. |

### 5.3 IMU

- **Zeroing:** keep the head still for the first 2 s after the ROS 2 layer starts. The IMU node zeroes its tilt over that time.
- **Axes:** run `ros2 topic echo /reachy/head_tilt` and press **Head Down** in the app. The `y` value should grow positive. If a different value moves, change `axis_map` (for example `-y,x,z`) until it does.
- **Measured pitch:** `use_imu_pitch` stays `false` until the axis check is done. Then set it to `true`, and the tracker uses the measured head pitch instead of the commanded one.

### 5.4 Timing constants

| Setting | Value | Meaning |
|---|---|---|
| `servo_lag_s` | 0.08 | Time for the servos to reach a command. If the head overshoots after quick moves, raise it a little. |
| `max_head_rate_dps` | 40.0 | Frames taken while the head turns faster than this are skipped. |
| `imu_window_s` | 0.03 | How far around each frame's timestamp to look for head motion. |

### 5.5 Conversation and movement

In `brain/brain.env` (restart the brain after a change):

| Setting | Value | Meaning |
|---|---|---|
| `ALIVE_SIZE` | 1.0 | How big the live movement is, from 0.3 to 1.5 |
| `OFFLINE_SILENCE_MS` | 350 | The pause that ends your sentence. Raise it if the robot answers before you finish. |
| `SWAY_LATENCY_MS` | 150 | Lower or raise it when the head sways too late or too early for the voice |

### 5.6 Sound

During conversations the phone's own speaker is used, and the brain can set its volume. The X5's 3.5 mm jack starts very quiet: raise it once with `amixer -c 0 sset DAC 191` and `amixer -c 0 sset HPL 171`, then save with `alsactl store`.

## 6. Safety

### 6.1 Ways to stop

| Method | What it does | Works when |
|---|---|---|
| **Hardware e-stop button** | Cuts the servos' 5 V supply. Every servo goes limp at once. | Always, even if the X5 hangs |
| **App EMERGENCY STOP** | Every servo limp, any move cancelled, and nothing moves until **Wake up** | The X5, brain and daemon are running |
| `/reachy/emergency_stop` service | The same as the app's button | The ROS 2 layer is running |
| `./robot.sh stop` | Tracking off, sleep, then limp. Not an emergency stop: it takes a few seconds. | The X5, brain and daemon are running |

**What the software stop guarantees**
- **Limp stays limp.** The mode is switched before the servos, and checked again before every pulse, so a pulse that is already on its way cannot switch a servo back on. In a stress test of 1,500 stops during fast moves, on a simulated servo board, no servo stayed on.
- **It stays on.** Talking, the tracker, the AI, a restart of the brain or a restart of the daemon do not end it. Only **Wake up** or **Motors on** do. Switching the X5 off and on starts fresh, with limp servos.
- **It never pretends.** When the servo board does not confirm that the servos are limp, the app says so and asks for the red button.

### 6.2 Releasing the hardware e-stop safely

The software cannot see the button ([known issue 4](#9-known-issues)). While it is pressed, the daemon and the tracker may keep commanding poses. When power returns, the servos jump straight to the last pose they were sent. So release it in this order:

1. Press the app's **EMERGENCY STOP** (or call `/reachy/emergency_stop`). This turns the motors off in software.
2. Release the hardware button.
3. Press **Wake up** in the app. The robot moves to its neutral pose slowly.

### 6.3 Motion limits

| Limit | Value | Enforced by |
|---|---|---|
| Tracking range | Yaw ±35°, 20° up, 15° down | `person_tracker` |
| Tracking speed | 60°/s; 15°/s when returning to centre | `person_tracker` |
| Live movement | Head at most 13° (16° sideways) and 7 mm around its pose; antennas 12° inwards to 70° outwards; body 14° around its direction | Voice brain |
| App buttons and the AI's moves | Head yaw ±45°, pitch ±30°, roll ±20°; body ±80°; antennas ±80° | Voice brain |
| Servo travel | Body and antennas ±80°; neck servos ±85° | PCA9685 backend |
| Servo speed | 180°/s | PCA9685 backend |

### 6.4 When something fails

| Failure | What the robot does |
|---|---|
| A servo-board wire comes loose | Under a second: it carries on when the wire is back. Longer: the motors go off, requests to move are refused, and the app says that the servo board is not answering. When the wire is back, the servos are limp until someone talks to the robot or presses **Wake up**. |
| The servo board loses its 3.3 V for a moment | It is set up again within half a second, and the robot carries on. |
| The daemon crashes | The servos go limp as it stops. If it is killed too suddenly for that, they hold their last pose until systemd starts it again (about 10 s), then go limp. |
| The daemon restarts | The servos start limp. While someone is talking with the robot, the brain wakes it again. After an emergency stop, nothing moves. |
| The daemon is stopped or the X5 shuts down | An awake robot goes to sleep first. A limp robot stays limp. |
| The internet drops, or Groq's limit is reached | The local language model writes the reply; the app shows **Offline backup** and the reason. |
| The phone disconnects | The robot keeps tracking. The app reconnects by itself. |

**The tracker sends nothing** while the motors are not `enabled`, while the emergency stop is on, while a move is playing, or while tracking is switched off. Its status always says why (`reason`). With nobody in view for 3 s, the head returns slowly to centre.

### 6.5 Electrical

- The servos and the X5 have separate supplies, with their grounds joined, so servo current spikes cannot reset the board.
- The 5 V 6 A supply powers the nine MG90S servos; the e-stop button sits in its + lead.
- The PCA9685 repeats its last pulses on its own for as long as it has power. That is why stopping always means telling it to stop, or cutting the servo supply.
- **Heat:** the SoC reached 62 °C during the benchmark, with everything running. `./robot.sh status` shows it.

### 6.6 Network and secrets

| Program | Port | Reachable from |
|---|---|---|
| Voice brain | 8765 | Home Wi-Fi only, with the phone token; never port-forwarded |
| TROS web view | 8000 | Home Wi-Fi, only while the ROS 2 layer runs (it shows the camera) |
| Servo daemon | 8100 | The board only (127.0.0.1) |
| `llama-server` | 8080 | The board only (127.0.0.1) |

- The Groq API key and the phone token live only in `brain/brain.env` (permissions 600). They are never committed, never put in the app, never logged and never published on a ROS 2 topic.
- **What leaves the board:** online, the text of what you said and the last few messages go to Groq. Your voice stays on your own Wi-Fi. In `offline` mode nothing goes out.
- **Pollen's telemetry:** Pollen's daemon sends anonymous usage data to Pollen's PostHog account unless you turn it off. To turn it off, add `Environment=REACHY_MINI_TELEMETRY=off` under `[Service]` in `/etc/systemd/system/reachy-daemon.service`, then run `systemctl daemon-reload` and restart the daemon.
- Screenshots, videos and the repository never show a Wi-Fi password, token, key or device serial.

## 7. Timing and sensor fusion

| Stream | Rate | Timestamp |
|---|---|---|
| Camera frames | 30 Hz | Wall clock at capture (`mipi_frame_ts_type: realtime`) |
| YOLOv8n detections | 30 Hz | The frame's capture time; they arrive about 51 ms after it |
| IMU samples | about 90–100 Hz | Wall clock when read |
| Head pose and the brain's offset | 10 Hz, interpolated | Wall clock when read |
| Head commands | 15 Hz | Wall clock |

For every detection, the tracker uses the frame's own timestamp:

1. **Motion gate:** it takes the largest IMU turn rate within ±30 ms of the frame. If the head was turning faster than 40°/s, the frame is skipped: it is blurred, and the head's pose is uncertain.
2. **Pose at capture:** it looks up the head pose it commanded 80 ms before the frame (the servos' lag), which is where the head really was when the frame was taken, and adds the person's angle in the image to that pose. This removes the detection delay from the control loop, so the head does not overshoot.
3. **The robot's own movement:** the brain's nods, tilts and speech sway come on top of the commanded pose. The bridge reads them from the daemon and publishes them as `/reachy/head_offset`; the tracker adds them at the same moment in time. Without this, it mistook the robot's own sway for a moving person and made it bigger: 34° from side to side instead of 26°, in a test with Pollen's daemon and a simulated camera.
4. **Measured pitch (optional):** with `use_imu_pitch: true`, the IMU's measured pitch at the frame time replaces the commanded pitch.

`/reachy/tracking_status` counts the frames used and the frames skipped because the head was moving.

## 8. Performance

Measured on the robot in December 2026. The vision numbers come from `ros2/benchmark.sh`, the reply times from the brain's log. Full tables and the BPU-path proof: [benchmark.md](benchmark.md).

| Test | Result | Date |
|---|---|---|
| YOLOv8n alone on the BPU (`hrt_model_exec`) | 7.1 ms, 140 FPS with 1 thread; 266 FPS with 2 threads | 11 Dec |
| Camera + YOLOv8n + head tracking | 30.5 FPS (the camera's rate); BPU inference 6–7 ms; frame to result 48 ms (median) | 11 Dec |
| The same, with a voice conversation | 30.4 FPS; CPU 36 % of 8 cores; BPU load 11 % | 11 Dec |
| Online reply (Groq), from your last word to the robot's first sound | 2.0 s median, 1.5–3.2 s (12 replies) | 23 Dec |
| Offline reply (Qwen2.5-3B on the X5) | 7.9 s median, 5.7–10.0 s (4 replies) | 23 Dec |

How these compare with the targets of Stage 2 is in [PROPOSAL.md](../PROPOSAL.md#results-against-these-targets).

**Tests.** The brain, the ROS 2 nodes, the tracker's maths and the servo backend have automatic tests ([`tests/`](../tests/README.md)). They run on any PC, against stand-ins for the hardware. Brain 0.5 and the servo backend were also run together with Pollen's real daemon and a simulated servo board, through conversations, a daemon restart, a loose wire, an emergency stop and sleep. The same versions were then tested on the robot on 23 December: waking up, moving while talking, following a person, and the emergency stop.

## 9. Known issues

1. **Groq's free limits.** In December 2026 the free plan allowed 10 requests a minute and 100 a day for `openai/gpt-oss-20b` ([Groq's list](https://console.groq.com/docs/rate-limits)). One spoken reply is one request. In `auto` mode the local model answers when the limit is reached; in `online` mode the robot says so.
2. **Memory.** Linux sees 3.0 GiB. `llama-server` keeps about 1.8 GB loaded even when idle, so with everything running about 2.9 GiB is in use and the 4 GB swap file takes the rest (731 MB of swap in use, and no process killed for lack of memory, on 11 December). Offline replies can slow down when parts of the model are swapped out. For an online-only session, `systemctl stop llama-server` frees 1.8 GB.
3. **Offline replies are slow.** The first sound comes 5.7–10 s after the question (4 replies on 23 December, median 7.9 s), against a goal of 5 s. About 6 s of that is the language model reading the question and writing its first words.
4. **The software cannot see the e-stop button.** No GPIO sense line is wired, so the daemon does not know that the servos lost power. Follow [section 6.2](#62-releasing-the-hardware-e-stop-safely) when releasing the button.
5. **No servo feedback.** MG90S servos do not report their position, so `/reachy/joint_states` shows the daemon's targets, not measured angles.
6. **The tracker pauses during moves.** While the brain plays an emotion or a dance, the head stops following you until the move ends. This is on purpose, so tracking and moves never fight.
7. **People only.** The robot follows people, not faces, and does not read hand gestures.
8. **One camera.** The second eye mount in the head is empty.
9. **A servo board that is missing at start-up** needs a restart of the daemon after the wire is fixed (`./robot.sh recover`). A wire that comes loose later heals by itself.
10. **TROS nodes crash when stopped.** After `stop_tracking.sh` or Ctrl+C, `mipi_cam` and `dnn_node_example` may print "process has died" (exit codes −6 and −7). This happens only after the stop signal and does no harm.
11. **Camera calibration warning.** `mipi_cam` prints "get camera calibration parameters failed". There is no lens-calibration file, and the tracker does not need one.
12. **IMU in Python.** The IMU node reaches about 90 Hz rather than 100 Hz, and the four Python nodes together use about one CPU core of eight.
13. **IMU pitch not used yet.** `use_imu_pitch` stays off until the axis check in [section 5.3](#53-imu) is done.
14. **Board time zone.** The X5's clock is set to China time (UTC+8), so its logs read 2.5 hours ahead of India time.

**Fixed**
- **23 December 2026**
  - The PCA9685 and the IMU were on each other's I2C buses, so no servo moved. The settings now match the wiring (PCA9685 on bus 5, IMU on bus 0).
  - An emergency stop pressed in the app during a move could leave some servos switched on: 62 of 200 stops in the stress test. Now none of 1,500 do.
  - Stopping the daemon woke a limp robot to put it to sleep. A limp robot now stays limp.
  - The brain forgot an emergency stop when it restarted.
  - After a daemon restart the robot stayed limp for the rest of the conversation. Now talking to it wakes it.
  - The app showed the robot as online while the servo board was missing.
  - The tracker chased the robot's own speech sway.
- **11 December 2026**
  - `start_tracking.sh` picked YOLOv8's segmentation model, because its config sorts first. It now skips segmentation, pose, OBB and classification configs.
  - `benchmark.sh` stopped while loading TROS, because of its strict unset-variable mode. That mode is now paused while TROS loads.

## 10. Recovery

Start with `./robot.sh status`: it checks every part and marks problems with `!!`. `./robot.sh recover` restarts everything in the right order.

| Symptom | Check | Fix |
|---|---|---|
| The app cannot connect | The phone and the X5 on the same Wi-Fi; `./robot.sh status` | `systemctl restart reachy-brain`. On a guest network that keeps devices apart, use the phone's own hotspot. |
| The app connects, but nothing moves | Is the e-stop button pressed? Is the servo supply on? Is the emergency stop on in the app? | Follow [section 6.2](#62-releasing-the-hardware-e-stop-safely), then press **Wake up** |
| "The servo board is not answering" | `i2cdetect -y 5` should show `40` | Check `bus: 5` in `config/servo_calibration.yaml` and the wires on pins 1, 3, 5 and 6, then `./robot.sh recover` |
| The PCA9685 or the IMU is missing | `for b in 0 5; do i2cdetect -y $b; done`: `40` and `70` are the PCA9685, `68` is the IMU | When they are on each other's buses, swap the wires or the two `bus:` settings |
| The head does not track | `ros2 topic echo --once /reachy/tracking_status`: its `reason` says why | Motors off or emergency stop: press **Wake up**. Move playing: wait. Switched off: call `/reachy/tracking/enable` with `true`. |
| The head turns away or nods the wrong way | — | Set `flip_x` or `flip_y` to `true` in `ros2/config/reachy_ros.yaml`, then restart the ROS 2 layer |
| No detections | `ros2 topic hz /hobot_dnn_detection`; `grep -aiE "error\|fail" /tmp/reachy_ros.log` | `./robot.sh stop`, check the camera cable with the power off, then start again |
| Detections at about 60 per second | Two pipelines are running | `./ros2/stop_tracking.sh`, then start once |
| The IMU node reports read errors | `i2cget -y 0 0x68 0x75` should print `0x74` | Check the IMU wires on pins 27 and 28 and `bus: 0` in `ros2/config/reachy_ros.yaml` |
| The robot answers with the offline voice brain although there is internet | The app shows the reason, for example "Groq limit reached" | Wait for the limit to reset, or run `bash brain/scripts/set_groq_key.sh` when the key was refused |
| Replies get very slow | `free -m` and `swapon --show` | Stop head tracking when not needed; for an online-only session, `systemctl stop llama-server` frees 1.8 GB |
| Anything else is stuck | — | `./robot.sh recover`. As a last resort, `reboot`. |
