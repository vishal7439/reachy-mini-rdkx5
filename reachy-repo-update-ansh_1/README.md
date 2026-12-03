# Reachy Mini on RDK X5

A faithful replica of [Pollen Robotics' Reachy Mini](https://github.com/pollen-robotics/reachy_mini) desktop robot, rebuilt around a D-Robotics **RDK X5**. It keeps the same 9-servo mechanism, look and moves: a head on a six-servo Stewart-platform neck, a turning body and two antennas. It uses MG90S servos on a PCA9685, 3D-printed parts, a MIPI camera with detection on the X5's BPU, and a voice brain that keeps working offline.

This is **Ansh Pal**'s entry for the **D-Robotics Robotics Dream Keeper Challenge 2026 Winter**, built with help from his senior **Vishal Bharti** (DUG Sagar lead).

| Stage | State | Where |
|---|---|---|
| 1 · Ignite | Evidence done on 2 Dec 2026: flash and SSH, camera over MIPI, YOLOv8n on the BPU at 30 FPS | [Stage 1 evidence](#stage-1-evidence) |
| 2 · Build | Proposal, architecture and engineering plan written. The robot software already runs on the bench (see [Build status](#build-status-2-december-2026)) | [PROPOSAL.md](PROPOSAL.md), [docs/architecture.md](docs/architecture.md), [docs/engineering-plan.md](docs/engineering-plan.md), [ROADMAP.md](ROADMAP.md) |
| 3 · Launch | In progress, due 15 Dec 2026 | [ROADMAP.md](ROADMAP.md) |

## Stage 1 evidence

All three runs are on the project's RDK X5, on 2 December 2026.

| Evidence | What it shows | Screenshot |
|---|---|---|
| A · Flash and SSH | RDK OS 3.5.0 flashed with RDK Studio (`cat /etc/version`), an SSH session from the PC (`who`), and internet access (`ping github.com`, 3 of 3 replies) | [stage1-A-flash-ssh.png](docs/images/stage1-A-flash-ssh.png) |
| B · Sensor: camera | IMX219 camera over **MIPI CSI**, read by the ROS 2 node `mipi_cam` (`[init]->cap imx219-30fps init success`). 1920×1080 at 30.4 FPS into the encoder and web view | [stage1-B-camera-mipi.png](docs/images/stage1-B-camera-mipi.png) |
| C · AI: YOLOv8 on the BPU | YOLOv8n (640×640, 80 COCO classes) running continuously on the camera stream through TROS `dnn_node_example`. Boxes drawn live in the browser at **30 FPS** with a **63 ms** AI delay, SoC at 46.8 °C. The node's log shows 30 FPS in and out, with the BPU inference itself taking 6–13 ms per frame | [stage1-C-yolov8-bpu.png](docs/images/stage1-C-yolov8-bpu.png), [log](docs/images/stage1-C-yolov8-log.png) |

![YOLOv8 on the RDK X5 BPU](docs/images/stage1-C-yolov8-bpu.png)

Faces in screenshot C are blurred for privacy; the boxes, the FPS and the AI delay are as captured.

## Build status (2 December 2026)

Working on the bench, before assembly:

- **Servos:** the PCA9685 (I2C5, address 0x40) drives all nine MG90S servos from the X5 ([`tools/servo_sweep.py`](tools/servo_sweep.py)).
- **IMU:** the GY-521 module answers on I2C bus 0 at 0x68 and streams live readings ([`tools/imu_check.py --bus 0`](tools/imu_check.py)). Its chip reports `WHO_AM_I` 0x74, an MPU-6500-family part with the same registers as the MPU6050.
- **Pollen's daemon** (`reachy_mini` 1.15.1, Python 3.12) runs with this project's PCA9685 backend ([`daemon/`](daemon/README.md)) on 127.0.0.1:8100. Pollen's `wake_up`, `goto_sleep`, emotions and dances play on the real servos.
- **Voice brain 0.2** ([`brain/`](brain/README.md)):
  - **Online:** Gemini Live.
  - **Offline:** Silero VAD, SenseVoice, Qwen2.5-3B on llama.cpp and Piper, all on the X5's CPU.
  - **Moves:** the robot plays emotions and moves while it talks.
  - **Wake word:** an offline "Hey Reachy" keyword spotter.
  - **Control from the phone:** an API with an emergency stop.
- **Start at boot:** three systemd services, `reachy-daemon`, `llama-server` and `reachy-brain`.
- **Phone app** ([`android/ReachyX5App`](android/ReachyX5App/README.md)):
  - **Version 0.1** is installed on the Oppo F27. It held an offline conversation through the X5, and the brain started the matching emotion move.
  - **Version 0.2** adds the Auto/Online/Offline switch, a Controls tab with every move, and an emergency stop button. It is built; its first test on the phone is next.

Not done yet:
- **Assembly** of the printed robot.
- **Parts to buy:** the hardware e-stop button and the 5 V, 6 A servo supply.
- **ROS 2:** the nodes (`src/`, `launch/`) with face tracking and gestures on the BPU.
- **Offline speed:** replies take 6–15 s to the first sound, against a 5 s goal.

## Hardware

| Part | Interface | State |
|---|---|---|
| RDK X5, 4 GB | 5 V / 5 A USB-C power, Wi-Fi | Running RDK OS 3.5.0 |
| IMX219 camera | MIPI CSI | Working, 1080p at 30 FPS |
| Wired 4-pole earphones | 3.5 mm jack, ES8326 codec | Playback working |
| PCA9685 and 9 MG90S servos | I2C5 on pins 3 and 5, address 0x40 | All nine move from Pollen's daemon on the bench (bench supply: a phone charger) |
| IMU, GY-521 module (chip reports as MPU-6500 family) | I2C bus 0, address 0x68 | Live readings on the bench; its jumper wires will be soldered before assembly |
| Oppo F27 | Wi-Fi | The robot's mic and speaker for conversations |

The full bill of materials is in [docs/engineering-plan.md](docs/engineering-plan.md#bill-of-materials).

## Setup

### 1. Flash and connect the RDK X5

1. Install and activate [RDK Studio](https://developer.d-robotics.cc/en/rdkstudio) on the PC.
2. Flash RDK OS 3.5.0 (Ubuntu 22.04) to the TF card with RDK Studio, then boot the X5 from it.
3. Connect the X5 to Wi-Fi and add it as a device in RDK Studio.
4. Click **Open terminal** in RDK Studio. This opens an SSH session to the board, logged in as `root`.

For work in the project folder, switch to the `sunrise` user. Paste `su - sunrise` **on its own line**; any lines pasted together with it are lost while the new shell starts.

### 2. Free memory for AI (once)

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

## Commands

All commands below run in the RDK Studio terminal as `root`, the way D-Robotics' examples run.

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

## Robot software on the X5

Each part has its own README with the full steps:

1. **Servos and Pollen's daemon:** [daemon/README.md](daemon/README.md). It covers wiring, uv with Python 3.12, `reachy_mini` 1.15.1 and the PCA9685 backend.
2. **Voice brain:** [brain/README.md](brain/README.md). It covers the Python environment, the offline models, llama.cpp, `brain.env`, the wake word and the three systemd services.
3. **Phone app:** [android/ReachyX5App/README.md](android/ReachyX5App/README.md). Build it in Android Studio, then enter the X5's IP and your phone token in Settings.

The project lives in `/home/sunrise/reachy-mini-rdkx5` on the board, which is the path the service files use. Once the services are installed, the robot starts by itself at boot:

```bash
systemctl status reachy-daemon llama-server reachy-brain --no-pager
sudo journalctl -u reachy-brain -f          # the brain's live log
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
| Offline voice brain | Python 3.10 venv; sherpa-onnx 1.13.8, numpy 2.2.6, aiohttp 3.14.5 |
| llama.cpp (for the offline language model) | commit `e5cd6e3` (1 Dec 2026), built on the board |
| Offline models | Silero VAD, SenseVoice int8 (2024-07-17), Piper `en_US-lessac-medium`, Qwen2.5-3B-Instruct Q4_0 |
| Wake word model | sherpa-onnx keyword spotter `zipformer-gigaspeech-3.3M-2024-01-01` (int8) |
| Pollen's daemon | `reachy_mini` 1.15.1 on Python 3.12.16, through uv 0.13.12; smbus2 0.6.1 |
| Phone app | Kotlin and Jetpack Compose; Android Gradle plugin 8.7.3, Kotlin 2.0.21; tested on Android 16 |

To print the installed TROS versions:

```bash
apt list --installed 2>/dev/null | grep tros-humble
```

## Troubleshooting

These are real problems met while bringing up this board.

| Problem | Cause and fix |
|---|---|
| The RDK Studio terminal always opens as `root` | RDK Studio logs in as `root` (shown as `root@<IP>:22` at the top right). Paste `su - sunrise` on its own line, then the `cd` line. `exit` returns to root. |
| Commands pasted together with `su - sunrise` do nothing | They are read while the new shell starts and get dropped. Paste `su` alone. |
| Camera log shows `[init]->cap capture init failture`, and the web view is empty | The launch file doesn't match the camera. `mipi_cam_dual_channel*` is only for D-Robotics' stereo modules; a single IMX219 needs `mipi_cam_websocket.launch.py`. Check what answers with `i2cdetect` (see Setup). |
| `i2cdetect` shows nothing for the camera | Power off, reseat both ends of the ribbon, and check that the CAM end is at the camera. Only plug the camera in with the board off. |
| `Hobot_Codec has not received image` or `Websocket did not receive image data` | The camera node has stopped. Read the first `[ERROR]` line from `mipi_cam` in the log. |
| `mipi_cam ... free(): invalid pointer` after Ctrl+C | Printed while the node shuts down. It is harmless. |
| YOLO prints `Inconsistency between the hbrt library version 3.15.55.0 and the model build version 3.15.49.0` | A version warning for the model shipped with RDK OS. Detection runs normally. |
| Earphones are very quiet | `DAC` and `HPL` both start at -20 dB. Set them as in Commands, then `sudo alsactl store` to keep them after a reboot. |
| The headset mic records only silence | The jack needs a 4-pole headset, pushed fully in. The robot uses the phone's mic for conversations. |
| `git clone` fails with `RPC failed; curl 16 Error in the HTTP2 framing layer` | `git config --global http.version HTTP/1.1`, then clone again. |
| A long paste looks jumbled in the RDK Studio terminal | Only the display is affected. Check files with `sha256sum -c` instead of reading the screen. |
| Memory runs short with large models | Turn off the desktop and add swap (Setup step 2). Stop llama-server with `sudo systemctl stop llama-server` before running vision demos. |
| `tools/imu_check.py` finds nothing on bus 5 | On this board the IMU answers on I2C bus 0: `i2cdetect -y 0` shows `68`. Run `tools/imu_check.py --bus 0`. |
| IMU reads fail now and then while the board is moved | Loose jumper wires. Solder the IMU's wires before assembly. |
| The daemon exits with `Namespace GstApp not available` | `sudo apt install -y gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0` (see [daemon/README.md](daemon/README.md)). |
| Gemini closes the session with `1011 You exceeded your current quota` | The free-tier quota of the Gemini API project is used up. It resets daily at midnight Pacific time (1:30 PM in India). Meanwhile, tap **Offline** in the app. |
| The robot answers sounds from the room that nobody said to it | Turn on the wake word (`WAKE_WORD=on` in `brain.env`). It then listens only after "Hey Reachy". |

## Repository layout

```text
reachy-mini-rdkx5/
├── brain/                 voice brain 0.2: online and offline, wake word, control API, service files
├── daemon/                PCA9685 backend and launcher for Pollen's daemon
├── config/                servo_calibration.yaml
├── tools/                 bench tools: servo_sweep.py, imu_check.py
├── android/ReachyX5App/   the phone app (Kotlin, Jetpack Compose)
└── docs/                  architecture, engineering plan, evidence screenshots
```

The ROS 2 packages (`src/`), launch files (`launch/`), tests and the print files are added in Stage 3, as described in [docs/engineering-plan.md](docs/engineering-plan.md#repository-structure).

## Security

The Gemini API key and the phone token live only on the board, in `brain.env` (permissions 600), which `.gitignore` keeps out of this repository. No screenshot here shows a Wi-Fi password, token, key or device serial.

## License and credits

The code in this repository is under the Apache License 2.0. The robot's design, motion software and moves come from Pollen Robotics' Reachy Mini; see [NOTICE](NOTICE). Camera, codec, web view and YOLO examples are from D-Robotics' TogetheROS.Bot.
