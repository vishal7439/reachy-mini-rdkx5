# Reachy Mini on RDK X5

A replica of [Pollen Robotics' Reachy Mini](https://github.com/pollen-robotics/reachy_mini) desktop robot, rebuilt around a D-Robotics **RDK X5**. It keeps the same 9-servo mechanism, look and moves: a head on a six-servo Stewart-platform neck, a turning body and two antennas. It uses MG90S hobby servos on a PCA9685, 3D-printed parts, and the RDK X5 inside the head.

- **It sees you.** YOLOv8n runs on the X5's BPU at 30 FPS, and the head follows the person in front of it.
- **It talks with you.** Speech recognition and the voice run on the X5. Groq writes the replies when there is internet; a 3-billion-parameter model on the X5 takes over when there isn't.
- **It moves like it is alive.** All nine servos react while you talk, while it thinks and while it answers.
- **It stops when you want.** A hardware button in the servo supply and an emergency stop in the phone app.

This is **Ansh Pal**'s entry for the **D-Robotics Robotics Dream Keeper Challenge 2026 Winter**. He leads the team: Arya, Anjali, Utkarsh, Ujjwal, Shourya and Jaiditya. Their senior **Vishal Bharti** (DUG Sagar lead) helped with the build.

## The three stages

| Stage | Deliverable | Where |
|---|---|---|
| **1 · Ignite** | Flash and SSH, camera, YOLOv8 on the BPU | [Stage 1 evidence](#stage-1-evidence) |
| | Setup, commands, dependencies, troubleshooting | [Setup](#set-up-the-board-once), [Commands](#stage-1-commands), [Dependencies](#dependencies), [Troubleshooting](#troubleshooting) |
| **2 · Build** | Concept, users, innovation, measurable goals | [PROPOSAL.md](PROPOSAL.md) |
| | Data flow, modules, compute allocation, ROS 2 graph | [docs/architecture.md](docs/architecture.md) |
| | Parts list, schedule, risks, repository structure | [docs/engineering-plan.md](docs/engineering-plan.md) |
| | Roadmap | [ROADMAP.md](ROADMAP.md) |
| **3 · Launch** | Clone, build, launch, stop, recover | [Quick start](#quick-start) |
| | Architecture as built, interfaces, calibration, safety, known issues, recovery | [docs/technical-guide.md](docs/technical-guide.md) |
| | Benchmark and BPU-path proof | [docs/benchmark.md](docs/benchmark.md) |
| | Demo video | [We Built a Reachy Mini Robot with RDK X5](https://youtu.be/t9axYd2k184), 6:13, 1080p |

**State on 25 December 2026:** the robot is assembled and works from end to end, and the [demo video](https://youtu.be/t9axYd2k184) is online.

## Quick start

You need the robot ([printed parts](hardware/README.md), [parts list](docs/engineering-plan.md#bill-of-materials), [wiring](docs/technical-guide.md#21-hardware)) and an RDK X5 that is [set up once](#set-up-the-board-once). Everything below runs on the X5.

**1. Clone** as the `sunrise` user. The service files expect this folder:

```bash
sudo apt install -y git
git clone https://github.com/vishal7439/reachy-mini-rdkx5 ~/reachy-mini-rdkx5
cd ~/reachy-mini-rdkx5
```

**2. Build**

```bash
# Pollen's servo daemon, in its own Python 3.12
sudo apt install -y libgirepository1.0-dev libcairo2-dev pkg-config gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0
python3 -m pip install --user uv
~/.local/bin/uv venv --python 3.12 daemon/.venv
~/.local/bin/uv pip install --python daemon/.venv/bin/python -r daemon/requirements.txt

# The voice brain
cd brain
bash scripts/setup.sh                      # Python environment, and brain.env from the example
bash scripts/set_groq_key.sh               # asks for your Groq key without showing it
nano brain.env                             # set PHONE_TOKEN to a random password of your own
bash scripts/download_offline_models.sh    # speech and language models, 2.6 GB
bash scripts/install_llama_cpp.sh          # 10 to 20 minutes

# Start at boot
sudo cp scripts/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable reachy-daemon llama-server reachy-brain
```

The phone is the robot's mic and speaker. Build the app from [`android/ReachyX5App`](android/ReachyX5App/README.md) in Android Studio, and enter the same `PHONE_TOKEN` once in its Settings.

**3. Launch.** Switch the servo supply on, with the red button released, then:

```bash
cd ~/reachy-mini-rdkx5
sudo ./robot.sh start tracking
```

Open the phone app. It finds the robot, the robot wakes up and says hello, and you can talk. `http://<X5 IP>:8000` shows what the robot sees.

**4. Check, stop, recover**

| Command | What it does |
|---|---|
| `sudo ./robot.sh status` | One line for each part, with `!!` for a problem and what to do about it |
| `sudo ./robot.sh stop` | Tracking off, the robot goes to sleep, then its servos go limp |
| `sudo ./robot.sh recover` | When something is stuck: everything off and on again in the right order |
| `sudo ./robot.sh off` | Everything off, before you unplug it |

**Emergency:** press the **red button** in the servo supply, or **EMERGENCY STOP** in the app. To release the button safely, press EMERGENCY STOP in the app first, then release the button, then press **Wake up** ([why](docs/technical-guide.md#62-releasing-the-hardware-e-stop-safely)).

## How it works

```mermaid
flowchart LR
    CAM["IMX219 camera"] --> YOLO["YOLOv8n<br/>on the BPU, 30 FPS"]
    YOLO --> TRK["person tracker<br/>ROS 2"]
    IMU["IMU in the head"] --> TRK
    TRK -->|"where to look"| DAEMON["Pollen's daemon<br/>Stewart kinematics, 50 Hz"]
    PHONE["Phone<br/>mic and speaker"] <--> BRAIN["voice brain<br/>hears, answers, speaks, moves"]
    BRAIN <-->|"text"| LLM["Groq, or Qwen2.5-3B<br/>on the X5"]
    BRAIN -->|"nods, sway, emotions, dances"| DAEMON
    DAEMON --> PCA["PCA9685"] --> SERVOS["9 × MG90S"]
    BUTTON["red e-stop button"] -.->|"cuts the 5 V"| SERVOS
```

The full picture, with every topic, port and message, is in the [technical guide](docs/technical-guide.md#2-architecture).

| Measured on the robot | Result | Date |
|---|---|---|
| YOLOv8n alone on the BPU | 7.1 ms, 140 FPS | 11 Dec 2026 |
| Camera + YOLOv8n + head tracking | 30.5 FPS, 48 ms from frame to result | 11 Dec 2026 |
| The same, during a voice conversation | 30.4 FPS; CPU 36 %, BPU 11 % | 11 Dec 2026 |
| Online reply, from your last word to its first sound | 2.0 s (median of 12 replies) | 23 Dec 2026 |
| Offline reply, with the language model on the X5 | 7.9 s (median of 4 replies) | 23 Dec 2026 |

All tables are in the [benchmark](docs/benchmark.md).

## Stage 1 evidence

All three are from the project's RDK X5. The board was set up on 2 December 2026, and B and C were recorded that day. Screenshot A was taken on 23 December; its terminal log is from 2 December.

| Evidence | What it shows | File |
|---|---|---|
| A · Flash and SSH | RDK OS 3.5.0 flashed with RDK Studio (`cat /etc/version`), an SSH session from the PC (`who`), and internet access from the board (`ping github.com`, 3 of 3 replies) | [stage1-A-flash-ssh.png](docs/images/stage1-A-flash-ssh.png), [terminal log](docs/evidence/stage1-A-terminal.txt) |
| B · Sensor: camera | IMX219 camera over **MIPI CSI**, read by the ROS 2 node `mipi_cam` (`[init]->cap imx219-30fps init success`). 1920×1080 at 30.4 FPS into the encoder and web view | [stage1-B-camera-mipi.png](docs/images/stage1-B-camera-mipi.png) |
| C · AI: YOLOv8 on the BPU | YOLOv8n (640×640, 80 COCO classes) running continuously on the camera stream through TROS `dnn_node_example`. Boxes drawn live in the browser at **30 FPS** with a **63 ms** AI delay, SoC at 46.8 °C. The node's log shows 30 FPS in and out, with the BPU inference itself taking 6–13 ms per frame | [stage1-C-yolov8-bpu.png](docs/images/stage1-C-yolov8-bpu.png), [log](docs/images/stage1-C-yolov8-log.png) |

![YOLOv8 on the RDK X5 BPU](docs/images/stage1-C-yolov8-bpu.png)

Faces in screenshot C are blurred for privacy; the boxes, the FPS and the AI delay are as captured.

## Hardware

| Part | Interface | Notes |
|---|---|---|
| RDK X5, 4 GB | 5 V / 5 A USB-C power, Wi-Fi | RDK OS 3.5.0, in its official case, lying flat in the head |
| IMX219 camera | MIPI CSI | Behind one eye |
| PCA9685 with 9 MG90S servos | I2C bus 5 on pins 3 and 5, address 0x40 | Own 5 V 6 A supply, through the e-stop button |
| IMU, GY-521 module (its chip reports as MPU-6500 family) | I2C bus 0 on pins 27 and 28, address 0x68 | In the head |
| Phone (Oppo F27) | Wi-Fi | The robot's mic and speaker for conversations |
| Printed body | — | [`hardware/`](hardware/README.md), printed on a Bambu Lab A1 mini |

## Set up the board (once)

### 1. Flash and connect the RDK X5

1. Install and activate [RDK Studio](https://developer.d-robotics.cc/en/rdkstudio) on the PC.
2. Flash RDK OS 3.5.0 (Ubuntu 22.04) to the TF card with RDK Studio, then boot the X5 from it.
3. Connect the X5 to Wi-Fi and add it as a device in RDK Studio.
4. Click **Open terminal** in RDK Studio. This opens an SSH session to the board, logged in as `root`.

For work in the project folder, switch to the `sunrise` user. Paste `su - sunrise` **on its own line**; any lines pasted together with it are lost while the new shell starts.

### 2. Free memory for AI

RDK OS shows 3.0 GiB of memory to Linux. Turning off the desktop frees about 0.5 GiB, and a swap file absorbs short peaks:

```bash
sudo systemctl set-default multi-user.target
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swappiness.conf && sudo sysctl --system
sudo reboot
```

After the reboot, `free -h` should show about 2.7 GiB available.

### 3. Connect the camera

Switch the X5 off and unplug its power before touching the camera. If the ribbon cable's ends are marked, the end marked **CAM** goes to the camera and the end marked **RDK** goes to the board. Then check that the board sees the sensor:

```bash
i2cdetect -r -y 4; i2cdetect -r -y 6
```

The IMX219 answers at `10` on one of the two buses. D-Robotics' stereo modules answer at `32`, `33` and `50` (132GS) or `30`, `32` and `50` (230AI).

### 4. Connect the servo driver and the IMU

With the power off, wire the PCA9685 to pins 1 (3.3 V), 3 (SDA), 5 (SCL) and 6 (GND), and the IMU to 3.3 V, GND and pins 27 (SDA) and 28 (SCL). Never use pins 2 and 4 for them: those carry 5 V. Then check:

```bash
i2cdetect -y 5      # 40 and 70: the PCA9685
i2cdetect -y 0      # 68: the IMU
```

## Stage 1 commands

They run in the RDK Studio terminal as `root`, the way D-Robotics' examples run.

**Board check (evidence A)**

```bash
cat /etc/version; uname -a; who; ping -c 3 github.com
```

**Camera with the web view (evidence B).** Then open `http://<X5 IP>:8000` and click **Web Display**:

```bash
source /opt/tros/humble/setup.bash
ros2 launch mipi_cam mipi_cam_websocket.launch.py
```

**YOLOv8 on the BPU (evidence C).** Then open `http://<X5 IP>:8000` and click **Web Display**:

```bash
mkdir -p ~/yolo && cd ~/yolo && cp -r /opt/tros/humble/lib/dnn_node_example/config/ .
source /opt/tros/humble/setup.bash
export CAM_TYPE=mipi
ros2 launch dnn_node_example dnn_node_example.launch.py dnn_example_config_file:=config/yolov8workconfig.json dnn_example_image_width:=1920 dnn_example_image_height:=1080
```

**Stop** any of these with **Ctrl+C**.

**Sound through the 3.5 mm jack.** The default volume is very low, so raise it once and save it:

```bash
amixer -c 0 sset DAC 191
amixer -c 0 sset HPL 171
sudo alsactl store
aplay -D plughw:0,0 some_file.wav
```

## Dependencies

| Component | Version on the board |
|---|---|
| RDK OS | 3.5.0 (Ubuntu 22.04, Linux 6.1.83, aarch64) |
| TogetheROS.Bot (`tros-humble`) | 2.5.2 |
| `tros-humble-mipi-cam` | 2.5.2 |
| `tros-humble-dnn-node-example` | 2.6.1 |
| `tros-humble-hobot-codec` | 2.3.5 |
| `tros-humble-websocket` | 2.3.2 |
| YOLOv8 model | `yolov8n_640x640_nv12`, from `/opt/hobot/model/x5/basic/yolov8_640x640_nv12.bin` (shipped with RDK OS) |
| Pollen's daemon | `reachy_mini` 1.15.1 on Python 3.12.16, through uv 0.13.12; smbus2 0.6.1 ([daemon/requirements.txt](daemon/requirements.txt)) |
| Voice brain | Python 3.10; sherpa-onnx 1.13.8, numpy 2.2.6, aiohttp 3.14.5 ([brain/requirements.txt](brain/requirements.txt), [requirements-offline.txt](brain/requirements-offline.txt)) |
| Speech models | Silero VAD, SenseVoice int8 (2024-07-17), Piper `en_US-lessac-medium` |
| Online language model | Groq, `openai/gpt-oss-20b` |
| Offline language model | Qwen2.5-3B-Instruct Q4_0 on llama.cpp, commit `e5cd6e3` (1 Dec 2026), built on the board |
| Wake word model | sherpa-onnx keyword spotter `zipformer-gigaspeech-3.3M-2024-01-01` (int8), optional |
| ROS 2 nodes | Python 3.10 with the `rclpy` of TROS Humble; nothing to install |
| Phone app | Kotlin 2.0.21 and Jetpack Compose; Android Gradle plugin 8.7.3; for Android 16 (Oppo F27) |

To print the installed TROS versions:

```bash
apt list --installed 2>/dev/null | grep tros-humble
```

## Troubleshooting

Start with `sudo ./robot.sh status`. Problems of the finished robot are in the [technical guide](docs/technical-guide.md#10-recovery), the voice brain's in [brain/README.md](brain/README.md#if-something-goes-wrong). These came up while bringing up the board:

| Problem | Cause and fix |
|---|---|
| The RDK Studio terminal always opens as `root` | RDK Studio logs in as `root` (shown as `root@<IP>:22` at the top right). Paste `su - sunrise` on its own line, then the `cd` line. `exit` returns to root. |
| Commands pasted together with `su - sunrise` do nothing | They are read while the new shell starts and get dropped. Paste `su` alone. |
| Camera log shows `[init]->cap capture init failture`, and the web view is empty | The launch file doesn't match the camera. `mipi_cam_dual_channel*` is only for D-Robotics' stereo modules; a single IMX219 needs `mipi_cam_websocket.launch.py`. Check what answers with `i2cdetect` (see the setup above). |
| `i2cdetect` shows nothing for the camera | Power off, reseat both ends of the ribbon, and check that the CAM end is at the camera. Only plug the camera in with the board off. |
| `Hobot_Codec has not received image` or `Websocket did not receive image data` | The camera node has stopped. Read the first `[ERROR]` line from `mipi_cam` in the log. |
| `mipi_cam ... free(): invalid pointer` after Ctrl+C | Printed while the node shuts down. It is harmless. |
| YOLO prints `Inconsistency between the hbrt library version 3.15.55.0 and the model build version 3.15.49.0` | A version warning for the model shipped with RDK OS. Detection runs normally. |
| No servo moves, and `i2cdetect -y 5` does not show `40` | The PCA9685 is on the other I2C bus, or a wire is loose. `for b in 0 5; do i2cdetect -y $b; done` finds it: `40` and `70` are the PCA9685, `68` is the IMU. Swap the wires, or change `bus:` in `config/servo_calibration.yaml` and `ros2/config/reachy_ros.yaml`. |
| IMU reads fail now and then while the board is moved | Loose jumper wires. Solder the IMU's wires before assembly. |
| Earphones are very quiet | `DAC` and `HPL` both start at -20 dB. Set them as above, then `sudo alsactl store` to keep them after a reboot. |
| The headset mic records only silence | The jack needs a 4-pole headset, pushed fully in. The robot uses the phone's mic for conversations. |
| `git clone` fails with `RPC failed; curl 16 Error in the HTTP2 framing layer` | `git config --global http.version HTTP/1.1`, then clone again. |
| A long paste looks jumbled in the RDK Studio terminal | Only the display is affected. |
| Memory runs short with large models | Turn off the desktop and add swap (setup step 2). `sudo systemctl stop llama-server` frees 1.8 GB. |
| The daemon exits with `Namespace GstApp not available` | `sudo apt install -y gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0` (see [daemon/README.md](daemon/README.md)). |
| The robot answers sounds from the room that nobody said to it | Turn on the wake word (`WAKE_WORD=on` in `brain.env`). It then listens only after "Hey Reachy". |

## Repository layout

```text
reachy-mini-rdkx5/
├── robot.sh               start, stop, check and recover the whole robot
├── brain/                 voice brain 0.5: speech, Groq and the offline model, live movement, app link, services
├── daemon/                PCA9685 servo backend and launcher for Pollen's daemon
├── ros2/                  ROS 2 layer 0.2: launch file, nodes, settings, benchmark
├── config/                servo_calibration.yaml
├── android/ReachyX5App/   the phone app 0.3 (Kotlin, Jetpack Compose)
├── hardware/              print files, assembly steps and the scripts behind the redesigned parts
├── tools/                 robot_check.py, servo_sweep.py, imu_check.py
├── tests/                 automatic tests for the brain, the ROS 2 nodes and the servo backend
└── docs/                  technical guide, benchmark, architecture, engineering plan, evidence
```

Each folder has its own README: [brain](brain/README.md), [daemon](daemon/README.md), [ros2](ros2/README.md), [android](android/ReachyX5App/README.md), [hardware](hardware/README.md), [tests](tests/README.md).

## Security

The Groq API key and the phone token live only on the board, in `brain/brain.env` (permissions 600), which `.gitignore` keeps out of this repository. The robot's port 8765 is for your home network only. No screenshot here shows a Wi-Fi password, token, key or device serial.

## License and credits

- **Code:** Apache License 2.0 ([LICENSE](LICENSE)).
- **Printed parts in `hardware/`:** Creative Commons BY-NC-SA 4.0, following Pollen Robotics' hardware license ([details](hardware/README.md#license)).
- **Pollen Robotics** made the Reachy Mini: its design, motion software, emotions and dances. This is an independent, non-commercial replica. See [NOTICE](NOTICE).
- **D-Robotics:** the camera, codec, web view and YOLO nodes are from TogetheROS.Bot (TROS).
