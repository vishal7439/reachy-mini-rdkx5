# Engineering plan: Reachy Mini on RDK X5

Version 2.2 · 2 December 2026 · Ansh Pal, with Vishal Bharti

> **This is the Stage 2 plan.** How the build went is in [ROADMAP.md](../ROADMAP.md), and the robot as built is in [technical-guide.md](technical-guide.md).

This document covers the Stage 2 engineering deliverables:
- [Bill of materials](#bill-of-materials)
- [Schedule](#schedule)
- [Top five risks](#top-five-risks)
- [Repository structure](#repository-structure)

## Bill of materials

| Part | Qty | Supplier or SKU | Voltage and interface | Status |
|---|---|---|---|---|
| RDK X5, 4 GB | 1 | D-Robotics RDK X5 | 5 V / 5 A USB-C; 40-pin header; MIPI CSI | Have, running RDK OS 3.5.0 |
| microSD (TF) card | 1 | 64 GB or larger, A1/U3 class | Boot drive for the X5 | Have, in use |
| X5 power adapter | 1 | 5 V / 5 A USB-C, the official adapter or an equivalent | 5 V, USB-C | Have, in use |
| MIPI camera, IMX219 | 1 | IMX219 camera module and CSI ribbon cable | MIPI CSI; sensor on I2C at 0x10 | Have, working at 1920×1080 and 30 FPS |
| MPU6050 IMU module | 1 | GY-521 breakout (its chip reports `WHO_AM_I` 0x74, an MPU-6500-family part) | 3.3 V; I2C bus 0, address 0x68 | Have, live readings on the bench |
| PCA9685 16-channel servo driver | 1 | Adafruit 815 or a compatible board | 3.3 V logic; I2C5, address 0x40; V+ 5 V for the servos; OE pin | Have, driving the servos on the bench |
| MG90S metal-gear micro servo | 9, plus 2 spares | TowerPro MG90S | 4.8–6 V; 50 Hz PWM | Have, all nine tested |
| Servo power supply | 1 | 5 V supply rated 6 A or more | 5 V DC to the PCA9685's V+ | Have: 5 V 6 A, in use since 10 December |
| Electrolytic capacitor | 1 | 1000 µF, 16 V | Across the PCA9685's V+ and GND | Recommended |
| E-stop | 1 | 22 mm latching mushroom button with two NC contact blocks | In the servo + lead; GPIO sense line at 3.3 V | Have, in the servo + lead since 11 December. The sense line is not wired |
| Heatsink and fan for the X5 | 1 | X5 heatsink with a 5 V fan | 5 V | Optional: the SoC stayed at 62 °C or below in the benchmark |
| Resistors | 2 | 10 kΩ for the e-stop pull-up; the OE pull-up sized at wiring | 3.3 V | Not used (no sense line) |
| Neck rods, ball joints and screws | As the print files need | To match the 85 mm rods and 40 mm servo arms; the list is in [`hardware/`](../hardware/README.md#other-hardware) | — | Have, on the robot |
| PLA filament | 1 spool | Bambu Lab PLA Basic, 1 kg | — | Have, printed |
| Wires | — | Dupont jumpers; 20–22 AWG silicone wire for servo power | — | Have, on the robot |
| Oppo F27 and a phone stand | 1 | Own phone (Android 16) | Wi-Fi to the X5, port 8765 | Have |
| Wired earphones, 4-pole | 1 | Any CTIA headset | X5 3.5 mm jack (ES8326 codec) | Have; used for bench audio tests |
| 3D printer | 1 | Bambu Lab A1 mini (180 mm bed) | — | Have |

Most parts were already owned, so costs are not listed. The Status column shows the state on 23 December.

**Power and wiring summary**
- **Two supplies, grounds joined:** the X5 has its own 5 V / 5 A adapter, and the servos have a separate 5 V supply through the PCA9685. Servo current never flows through the X5, whose 40-pin header can give only 1 A at 3.3 V and 1 A at 5 V.
- **Two I2C buses:** I2C5 on pins 3 (SDA) and 5 (SCL), at 3.3 V, carries the PCA9685 (0x40). The IMU answers on I2C bus 0 (0x68).
- **The camera** is plugged in or out only with the X5 switched off.
- **The e-stop's first contact** is in the servo supply's + lead. Its second contact and the PCA9685 OE pin go to two free X5 GPIOs, chosen at wiring time and added to the pin map.

**Servo channels** (in `config/servo_calibration.yaml`; used on the bench)

| PCA9685 channel | Servo |
|---|---|
| 0 | Body yaw |
| 1 to 6 | Neck servos 1 to 6 |
| 7 | Right antenna |
| 8 | Left antenna |

## Schedule

The dated plan, each phase's check and what really happened are in [ROADMAP.md](../ROADMAP.md). In short, as planned on 2 December:
- **2 December:** the RDK X5 runs the offline voice brain. Done.
- **2 December:** Stage 1 evidence: flash and SSH, the IMX219 camera over MIPI, YOLOv8n on the BPU at 30 FPS. Done.
- **3 December:** the repository with README and these Stage 2 documents, then the posts and the showcase PR.
- **4–8 December:** online brain and services, the servo backend and e-stop, assembly, then the ROS 2 nodes with BPU perception.
- **8 December, evening:** the fallback checkpoint (risk 1).
- **9–12 December:** benchmarks and the soak run, the README, and the video and final submission.
- **13–15 December:** buffer, with fixes only.

## Top five risks

| # | Risk | Mitigation | Trigger | Fallback |
|---|---|---|---|---|
| 1 | Printing or assembly runs late, or the Stewart neck binds | Print the large parts from 1 Dec. Assemble and test the neck first, with two servos before all six | The head is not following a face under ROS 2 by the evening of 8 Dec | Demo the full software on a simpler head (yaw and pitch servos, body yaw, antennas) with the same ROS 2 graph and brain. The Stewart neck follows after 15 Dec |
| 2 | The PCA9685 backend for Pollen's daemon takes too long: the daemon expects Dynamixel motors and Python 3.11 or newer | Start from the daemon's simulation mode, and keep the backend a thin class that only writes pulses. Give the daemon its own Python 3.12 through uv | `wake_up` does not run on the bench servos by 5 Dec | A daemon-compatible stand-in inside reachy_motion_bridge, with the calls the brain already makes (goto, play move, wake_up, goto_sleep) and our own Stewart kinematics. The brain stays unchanged |
| 3 | MG90S torque, jitter or brown-outs with nine servos on one supply | 5 V supply of 6 A or more, 1000 µF at the PCA9685, short thick power leads, speed cap of 180°/s | Resets, jitter above 2°, or the supply below 4.6 V on the bench | Gentler moves, fewer servos moving at once, and swapping weak servos for the spares |
| 4 | Memory, CPU or heat overload. The 3B offline model takes about 2.1 GiB, and with vision, the daemon and the nodes the total is about 3.7 GiB against 3.0 GiB available. The X5 is also inside a closed head | Desktop off (done, frees 0.5 GiB). 4 GB swap as a buffer. llama-server pinned to cores 4–7. Camera at 30 FPS. Fan and vents in the head | In the 9 Dec full-stack test: less than 300 MiB available, sustained swap-in, CPU above 85 % for 10 s, or SoC above 85 °C | Step 1: load the 3B only while the brain is offline; keyword commands cover the load time. Step 2: if that is too slow or memory is still short, use Qwen2.5-1.5B Q4_0 (about 1.1 GB) while vision runs. Perception drops to 15 FPS, with hand landmarks only when a hand is seen |
| 5 | Slow offline replies, or network trouble while recording or during judging. The offline first sound is 7.1–9.9 s today, against a 5 s goal | Start speaking on the first phrase, not the whole sentence. Separate cores for the language model and the voice. Brain in `auto` mode. A phone hotspot as backup. Links checked and public | Offline first sound still above 5 s after tuning, or Gemini errors and Wi-Fi drops in the 9 Dec soak run | Shorter answers (`LLM_MAX_TOKENS` lowered) and a short spoken acknowledgement while the model thinks. Record the voice scenes offline and present "works without internet" as a feature. Submit by 13 Dec |

**Status on 23 December:** risks 1 and 2 are retired: the full neck is assembled, and Pollen's daemon drives it. Risk 3: the nine servos run from a 5 V 6 A supply. Risk 4 was measured on 11 December: everything runs together, with 731 MiB in swap ([known issue 2](technical-guide.md#9-known-issues)). Risk 5: Groq replaced Gemini Live after its free quota ran out, and offline replies are still slower than the goal.

**Status on 2 December:** risk 2 is retired, because the PCA9685 backend runs Pollen's daemon and plays `wake_up`, emotions and dances on the bench servos. Risk 5 is real: one offline reply through the app took 15 s to the first sound. Risk 3 waits for the 6 A supply.

## Repository structure

**As built:** the current layout is in the [README](../README.md#repository-layout). The ROS 2 layer became one folder, `ros2/`, with plain Python nodes, its launch file and its settings, instead of `src/` and `launch/`. The plan of 2 December follows.

**On 2 December:** `brain/`, `daemon/`, `config/`, `tools/`, `android/ReachyX5App/` and `docs/` hold working code and documents. The other folders below are added as Stage 3 work lands. The bench tools are in `tools/`, and Stage 3 tests go in `tests/`.

Everything lives in one public GitHub repository, `reachy-mini-rdkx5`. It uses the folders the Winter rules name (`src/`, `launch/`, `models/`, `config/`, `docs/` and `tests/`), so the printed parts, the X5 code and the app change together.

```text
reachy-mini-rdkx5/
├── README.md              what it is, photos, Quick Start (clone, build, launch, stop, recover)
├── PROPOSAL.md            Stage 2 proposal
├── ROADMAP.md             schedule to 15 December
├── LICENSE                Apache-2.0
├── NOTICE                 credits to Pollen Robotics and D-Robotics
├── .gitignore             brain.env, venv/, models/downloads/, brain/models/
├── brain/                 the voice brain, running on the X5 today
│   ├── reachy_brain/          config, audio, tools, offline, gemini, robot, app
│   ├── tools/                 talk_offline.py, check_brain.py, mic_check.py, say_hello.py
│   ├── scripts/               setup, model download, llama.cpp build, systemd units
│   └── brain.env.example      settings template; the real brain.env is never committed
├── src/                   ROS 2 packages, built with colcon
│   ├── reachy_imu/            MPU6050 to /imu/data
│   ├── reachy_behavior/       face choice, IMU timing, gestures
│   ├── reachy_safety/         limits, watchdogs, e-stop, OE pin
│   ├── reachy_motion_bridge/  ROS 2 to Pollen's daemon
│   ├── reachy_voice_bridge/   ROS 2 to the voice brain
│   └── reachy_bringup/        shared launch pieces and systemd units
├── launch/                reachy_demo.launch.py (the one entrypoint), stage1_yolo.launch.py
├── config/                limits.yaml, servo_calibration.yaml, fusion.yaml
├── models/                download scripts and checksums only; files land in models/downloads/
├── daemon/                Pollen daemon setup (uv, Python 3.12) and the PCA9685 backend
├── android/ReachyX5App/   the phone app
├── hardware/
│   ├── cad/               part sources
│   ├── print/mg90s/       print-ready files for the A1 mini
│   ├── electronics/       wiring diagram, pin map
│   └── assembly/          assembly video and step photos
├── docs/                  architecture.md, engineering-plan.md, technical.md, benchmarks.md, calibration.md
│   └── images/            evidence screenshots and rendered diagrams
├── scripts/               install.sh, recover.sh, benchmark.sh
└── tests/                 brain and node tests, bench scripts, gesture test sheet
```

**Repository rules**
- **No secrets:** `brain.env` holds the phone token and the Groq key (until 18 December, a Gemini key). It stays on the board with permissions 600 and is listed in `.gitignore`. No screenshot shows a token, Wi-Fi password, key or device serial.
- **No large files:** the speech and language models (about 2.7 GB) are downloaded by script and never committed. The assembly video goes in a GitHub release or links to YouTube.
- **Tags:** `v0.1-stage1`, `v0.2-stage2` and `v1.0-demo` mark what each stage was judged on.
- **Showcase file:** `projects/AnshPal-Project-ReachyMiniX5.md` lives in a fork of the Winter challenge repository, not here. There is one file per participant, updated at each stage.
