# Proposal: Reachy Mini on RDK X5

Version 2.1 · 2 December 2026 · Ansh Pal, with Vishal Bharti
Robotics Dream Keeper Challenge 2026 Winter, Stage 2 (Build)

> **This is the Stage 2 proposal**, with the [results](#results-against-these-targets) added on 23 December 2026. What changed on the way is listed in the [technical guide](docs/technical-guide.md#1-what-changed-since-the-stage-2-plan).

## Concept

A faithful replica of Pollen Robotics' **Reachy Mini** desktop robot, rebuilt around a D-Robotics **RDK X5**. It uses the same 9-servo mechanism, look and moves: a head on a six-servo Stewart-platform neck, a turning body and two expressive antennas. The original uses Dynamixel servos driven from a Raspberry Pi or a laptop. This clone uses nine MG90S hobby servos on a PCA9685, 3D-printed parts and an RDK X5 inside the head.

The robot sees with an IMX219 camera on the X5's MIPI port, with detection on the X5's BPU. It feels its head's motion with an MPU6050 and holds conversations through an Oppo F27 phone standing behind it. When the internet drops, it keeps talking with a voice pipeline that runs entirely on the X5.

## Operating scenario and constraints

**Scenario.** A desk companion in a study room, lab or classroom, talking with one or two people 0.5 to 2 m away, under ordinary indoor light and room noise. It runs from its own two power supplies, without a PC.

**Constraints**

- **Heat:** the RDK X5 sits inside a closed head.
- **No servo feedback:** the nine MG90S servos are hobby servos and cannot report their position.
- **Memory:** Linux on the 4 GB X5 sees 3.0 GiB of memory, which vision, voice and the offline language model must share.
- **Network:** Wi-Fi can drop.
- **Speed:** replies must come fast enough to feel like a conversation.

## User and interaction model

**Users**
- Students and makers who want a friendly robot to talk to and learn from.
- Robotics clubs, such as D-Robotics user groups, that want an open robot they can rebuild.

**Interaction**
- **Talk:** people simply talk to it. The phone behind the robot carries their voice to the X5 over Wi-Fi.
- **Look:** the robot turns its head toward whoever is in front of it.
- **Gestures:** it reacts to thumbs-up, palm and "shush".
- **Respond:** it answers with speech, head moves and antenna emotions.
- **Watch:** the phone app shows the transcript, and a browser on port 8000 shows what the robot sees.

## Perceive, decide, act

**Perceive**
- **People, faces and hands**, detected and tracked on the BPU from the IMX219 camera at 1920×1080 and 30 FPS (TROS `mono2d_body_detection`).
- **Static hand gestures**, recognised on the BPU (TROS `hand_lmk_detection` and `hand_gesture_detection`).
- **Head tilt and turn** from the MPU6050 at 100 Hz.
- **Speech** from the phone's echo-cancelled mic, at 16 kHz.

**Decide**
- **reachy_behavior** picks the face to watch, fuses it with the IMU and maps gestures to actions.
- **The voice brain** chooses what to say and which move to make:
  - Online: Gemini Live.
  - Offline, all on the X5's CPU: Silero VAD, SenseVoice speech recognition, Qwen2.5-3B through llama.cpp, and a Piper voice.

**Act**
- **Pollen's daemon** turns head poses into nine servo angles with its Stewart-platform kinematics. It drives the PCA9685 at 50 Hz and adds speech sway, emotions and dances.
- **Replies** play through the phone's speaker.
- **reachy_safety** can stop all motion at any moment, and a hardware e-stop cuts servo power.

## Innovation compared with a stock demo

1. **A faithful Reachy Mini on hobby servos and an RDK X5.** It runs Pollen's own motion software through a new PCA9685 backend, instead of Dynamixel servos and a Raspberry Pi.
2. **A dual brain that switches by itself.** Gemini Live is used when online. When offline, a voice pipeline (speech recognition, a 3-billion-parameter language model and speech) runs on the X5's CPU, while the BPU keeps the vision running.
3. **Instant spoken commands.** A keyword matcher starts moves such as "look left" or "dance" the moment it hears them, before the language model has written a word.
4. **Camera and IMU fusion.** The tracker does not chase the robot's own head motion. The IMU also detects stalls in servos that cannot report their position.
5. **Gaze, gestures and voice in one ROS 2 graph.** A "shush" stops the robot mid-sentence, and a thumbs-up triggers a happy move.

## Measurable success targets

| Target | Goal | How it is measured |
|---|---|---|
| Detection rate on the BPU | ≥ 25 FPS, continuous, from a 30 FPS camera (YOLOv8n already runs at 30 FPS) | Web view FPS, node FPS log and `ros2 topic hz` |
| Camera frame to head command | ≤ 150 ms (P50) | Frame stamp against the head-target stamp |
| Tracking | Face kept within ±10° of the image centre while a person walks slowly past | Logged bearing error |
| Gestures | ≥ 90 % correct over 50 tries of thumbs-up, palm and "shush" | Test sheet in `tests/` |
| Voice reply, online | ≤ 1.5 s (P50) from the end of speech to the first audio | Brain logs |
| Voice reply, offline | ≤ 5 s (P50) from the end of speech to the first audio | `tools/talk_offline.py` and brain logs |
| Offline commands | Spoken move commands start within 2 s of the end of speech | Brain logs |
| Barge-in | The robot stops talking ≤ 300 ms after the person speaks | Brain logs |
| Online to offline | ≤ 15 s after the internet drops | Brain logs |
| Motion loop | 50 Hz, fewer than 1 % late cycles | Daemon timing log |
| E-stop | Servo power cut at once in hardware; software latch ≤ 100 ms | Video and safety log |
| Endurance | 30 minutes continuous, no reboot, SoC below 85 °C | `hrut_somstatus` log |
| Resources | CPU ≤ 70 % average, BPU ≤ 60 %, at least 300 MiB memory available and no sustained swapping | `htop`, `free -h` and `hrut_somstatus` |

## Results against these targets

State on 23 December 2026. Numbers come from the assembled robot unless noted; the vision numbers are from the [benchmark of 11 December](docs/benchmark.md).

| Target | Goal | Result |
|---|---|---|
| Detection rate on the BPU | ≥ 25 FPS | **Met:** 30.5 FPS with head tracking, 30.4 FPS with a conversation at the same time |
| Camera frame to head command | ≤ 150 ms (P50) | 51 ms (median) from frame to tracker, measured. The two 15 Hz loops behind it add about 70 ms on average, so about 120 ms in total (calculated, not measured). |
| Tracking | Face within ±10° | The head follows a walking person (checked by eye on 11 December). The error was not logged. |
| Gestures | ≥ 90 % correct | **Not built.** Person tracking and the conversation came first. |
| Voice reply, online | ≤ 1.5 s (P50) | Works with Groq. The brain logs the time of every reply; the numbers are not collected yet. |
| Voice reply, offline | ≤ 5 s (P50) | **Not met** in the tests of 2 December: 6 to 15 s to the first sound. The voice now starts at the first comma; not measured again. |
| Offline commands | Within 2 s | Clear commands ("look left", "dance") start their move without waiting for the language model. Not timed. |
| Barge-in | ≤ 300 ms | The robot stops after about a quarter of a second of your speech (by design). Not timed. |
| Online to offline | ≤ 15 s | **Met by design:** when Groq cannot be reached for 3 s, the local model writes that same reply. |
| Motion loop | 50 Hz, fewer than 1 % late | Runs at 50 Hz. Late cycles were not logged. |
| E-stop | At once in hardware, ≤ 100 ms in software | The button cuts the servo supply directly. The software stop left no servo on in 1,500 stress-test stops on a simulated servo board; its delay was not timed. |
| Endurance | 30 minutes, SoC below 85 °C | 62 °C at most during the benchmark. The 30-minute run is still to do. |
| Resources | CPU ≤ 70 %, BPU ≤ 60 %, ≥ 300 MiB free, no swapping | **CPU and BPU met:** 36 % and 11 %. **Memory partly:** 344 MiB available, but with 731 MiB in swap. |

## Measured on 2 December

These numbers come from the RDK X5 on 2 December 2026, before assembly (RDK OS 3.5.0, desktop off).

| What | Result |
|---|---|
| Speech recognition (SenseVoice int8, CPU) | 4.0 s of speech recognised in 1.30 s; 7.2 s in 2.40 s (about 3× faster than real time) |
| Voice (Piper `en_US-lessac-medium`, 2 threads) | 3.8 s of speech made in 2.98 s; 4.0 s in 2.87 s |
| Camera (IMX219, MIPI CSI, TROS `mipi_cam`) | 1920×1080 at 30.4 FPS into the encoder and web view |
| YOLOv8n 640×640 on the BPU (TROS `dnn_node_example`, 80 COCO classes) | 30 FPS live from the camera, 63 ms AI delay, SoC at 46.8 °C; two people detected in the Stage 1 test |
| Qwen2.5-3B-Instruct Q4_0 (llama.cpp, 8 threads) | Reads 56 ms per token and writes 202 ms per token (5.0 tokens/s) |
| The same with 4 threads | Reads 97 ms per token and writes 278 ms per token (3.6 tokens/s) |
| Offline conversation, end to end (2 runs) | Question heard correctly both times; first sound 7.1 s and 9.9 s after the question ended; whole answer ready after 10.7 s and 10.9 s |
| Spoken commands | "Please look left and dance for me" started `move_head left` and `dance` at once |
| Start-up | Voice models load in 18 s; the language model reads its instructions in 8.7 s, once after each start |
| Servos (bench) | Pollen's `wake_up`, `goto_sleep`, emotions and dances play on all nine MG90S through the PCA9685 backend |
| Offline conversation through the phone app | The question was heard correctly and the brain started the matching emotion; first sound after 15 s, so tuning is needed |
| "Hey Reachy" wake word (sherpa-onnx keyword spotter, CPU) | Model loads in 6.6 s on the X5, with no false wakes in silence. Before install, it caught the phrase in 31 of 36 synthesized test clips, and woke wrongly only on the similar-sounding "Hey Ritchie" |
| Memory | With the 3B loaded: 2.4 GiB used and 581 MiB available, out of 3.0 GiB |

The offline reply time is the main gap to the target, and two changes are planned. First, the voice will start on the first phrase of an answer instead of waiting for a whole sentence. Second, the language model will run on its own cores so it doesn't compete with speech recognition and the voice. The memory figure shows that the 3B model and the full vision stack will be tight together. The plan for that is in [risk 4](docs/engineering-plan.md#top-five-risks).

## Scope of the final demo

The final demo (Stage 3) will show:
- **Wake-up:** the robot wakes up and follows a face, with BPU detection running continuously.
- **Gestures:** a thumbs-up gives a happy move, a palm pauses it, and a "shush" stops its speech.
- **Conversation:** an online conversation with head sway and emotions, then the same conversation offline after the internet is switched off.
- **Safety:** an e-stop mid-move, with re-arm and a safe sleep.
- **Evidence:** a benchmark table, BPU load and the ROS 2 graph.

## Credits

The robot's design, motion software and moves come from [Pollen Robotics' Reachy Mini](https://github.com/pollen-robotics/reachy_mini), credited in the repository's NOTICE file. Perception uses D-Robotics' TogetheROS.Bot (TROS) packages.
