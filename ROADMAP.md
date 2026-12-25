# Roadmap: Reachy Mini on RDK X5

Version 3.1 · 25 December 2026 · Ansh Pal, with Vishal Bharti

The plan from the first boot to the final demo for the **Robotics Dream Keeper Challenge 2026 Winter**, with what happened. Submissions first closed on 15 December 2026; the organizers moved the closing date of Stage 3 to **31 December 2026**.

**Where it stands:** the robot is assembled and works from end to end, and the [demo video](https://youtu.be/t9axYd2k184) is online. Stage 3 is submitted: the showcase page is in pull request [#51](https://github.com/D-Robotics/Robotics-Dream-Keeper-Challenge-Winter/pull/51), and the final post is in [Ansh's Discord thread](https://discord.com/channels/1300358874280230994/1570148104974377011).

## Build phases

| Phase | Work | Done when | State |
|---|---|---|---|
| 0 · Design | MG90S version of the printed parts, the phone app, the voice brain code | Fit and motion checks pass over 89 neck poses | Done |
| 1 · RDK X5 and RDK Studio | RDK OS 3.5.0, SSH, swap, the offline voice brain on the board | The board hears a spoken question and answers it out loud, offline | Done, 2 Dec |
| 2 · Electronics bench test | PCA9685 with 1, then 9 servos; the IMU | Every servo sweeps from the X5; live IMU values | Done, 2 Dec |
| 3 · Daemon and servo backend | Pollen's daemon on Python 3.12, a PCA9685 backend, calibration, e-stop wiring | `wake_up` plays on the real servos, and the e-stop cuts them | Done: `wake_up` on 2 Dec, the e-stop button in the servo supply by 11 Dec |
| 4 · Print and assemble | Prints on the Bambu Lab A1 mini; neck, body and head assembly | The neck moves through its full range without binding | Done, 10 Dec, after redesigning the neck plate, the head chassis and the turntable |
| 5 · Bring it to life | Voice, emotions, dances and head sway together | A full conversation with moves | Done, 11 Dec. Since 23 Dec all nine servos move while you talk and while it answers |
| 6 · Senses | Person tracking on the BPU, camera and IMU timing | The head follows a person | Done, 11 Dec. Hand gestures were not built |
| 7 · Polish and share | Start at boot, benchmarks, documents, video | Published on YouTube, Discord and the showcase PR | Done, 25 Dec |

## Schedule

```mermaid
gantt
    title Reachy Mini on RDK X5, December 2026
    dateFormat YYYY-MM-DD
    axisFormat %d %b
    section Challenge
    Stage 1 evidence                  :done, s1, 2026-12-02, 1d
    Repository and Stage 2 documents  :done, s12, 2026-12-03, 1d
    Stage 3 documents and repository  :done, s3a, 2026-12-11, 13d
    Video, post and showcase PR       :done, s3b, 2026-12-24, 2d
    Stage 3 closes                    :milestone, dl, 2026-12-31, 0d
    section Build
    RDK X5, brain, daemon, servos     :done, p1, 2026-12-02, 1d
    Print, redesign, assemble         :done, p4, 2026-12-01, 10d
    ROS 2 tracking and benchmark      :done, p56, 2026-12-11, 1d
    Groq brain, voices, app 0.3       :done, p5b, 2026-12-17, 2d
    Servo fault fixed, brain 0.5      :done, p5c, 2026-12-23, 1d
```

| Dates | Work | State |
|---|---|---|
| 1 Dec | Winter plan; start printing the large parts | Done |
| 2 Dec | RDK OS 3.5.0, SSH, swap, desktop off; llama.cpp built on the board; the offline voice brain (Silero VAD, SenseVoice, Qwen2.5-3B, Piper) | Done (timings in [PROPOSAL.md](PROPOSAL.md#measured-on-2-december)) |
| 2 Dec | Stage 1 evidence: flash and SSH; the IMX219 camera over MIPI at 30 FPS; YOLOv8n on the BPU at 30 FPS | Done |
| 2 Dec | PCA9685 and IMU on the bench; Pollen's daemon with the PCA9685 backend; three systemd services | Done |
| 2 Dec | Brain 0.2: "Hey Reachy" wake word, app control and emergency stop; app 0.2 with a Controls tab | Done |
| 3 Dec | Public repository; Stage 2: this roadmap, [PROPOSAL.md](PROPOSAL.md), [architecture](docs/architecture.md) and [engineering plan](docs/engineering-plan.md); showcase PR | Done; the PR is merged |
| 4–5 Dec | Redesigned parts: neck plate, head chassis with camera mounts and a tray for the X5, turntable for 3 mm balls ([`hardware/`](hardware/README.md)) | Done |
| 10 Dec | Robot assembled with a 5 V 6 A servo supply; end-to-end tests start | Done |
| 11 Dec | ROS 2 layer: YOLOv8n on the BPU, IMU, head tracking; hardware e-stop wired in; [benchmark](docs/benchmark.md) | Done |
| 17–18 Dec | Groq replaces Gemini Live as the online brain; faster replies; the AI moves the servos; five voice styles; app 0.3 connects by itself | Done |
| 23 Dec | Servo fault found and fixed (the PCA9685 and the IMU were on each other's I2C buses); brain 0.5, safer servo backend, ROS 2 layer 0.2, `robot.sh`; all Stage 3 documents, tests and print files in this repository | Done |
| 25 Dec | [Demo video](https://youtu.be/t9axYd2k184) on YouTube, 6:13 | Done |
| 25 Dec | Final community post in [Ansh's Discord thread](https://discord.com/channels/1300358874280230994/1570148104974377011); Stage 3 showcase pull request [#51](https://github.com/D-Robotics/Robotics-Dream-Keeper-Challenge-Winter/pull/51) | Done |
| 31 Dec | Stage 3 closes | — |

## Checkpoints

- **8 December:** the plan was to switch to a simpler head if tracking did not work by then. The full neck was assembled on 10 December and followed a person on 11 December, so the fallback head was not needed.
- **9 December, memory test:** done on 11 December. Everything runs together with 344 MiB free and 731 MiB in swap, so the 3B offline model stayed ([known issue 2](docs/technical-guide.md#9-known-issues)).

## Decisions log

| Date | Decision |
|---|---|
| 23 Dec 2026 | The PCA9685 stays on I2C bus 5 and the IMU on bus 0, as in the Stage 2 plan; the settings follow the wiring |
| 23 Dec 2026 | Talking to the robot always wakes its servos, except after an emergency stop |
| 18 Dec 2026 | Gemini removed from the brain and from the app |
| 17 Dec 2026 | Groq writes the online replies as text; hearing and speaking stay on the X5 |
| 11 Dec 2026 | ROS 2 nodes as plain Python files, because the board has no `colcon` |
| 11 Dec 2026 | Perception: YOLOv8n person detection instead of `mono2d_body_detection` with gestures |
| 4 Dec 2026 | IMX219 behind the eye instead of the stereo camera; the X5 lies in its official case in the head |
| 2 Dec 2026 | The camera on the X5 is an IMX219 on the MIPI port (I2C address 0x10, 1920×1080 at 30 FPS) |
| 2 Dec 2026 | Stage 1 AI task: YOLOv8n on the BPU through TROS `dnn_node_example` |
| 2 Dec 2026 | Offline language model: Qwen2.5-3B-Instruct (Q4_0) on llama.cpp, chosen over the 0.5B for answer quality |
| 2 Dec 2026 | The X5 runs without its desktop (`multi-user.target`) to free about 500 MiB of memory |
| 1 Dec 2026 | The clone is the Winter entry |
| 1 Dec 2026 | ROS 2 Humble through TROS connects the modules; Pollen's daemon stays the motion layer behind a ROS 2 bridge |
| 1 Dec 2026 | TROS's web view keeps port 8000; Pollen's daemon moves to 8100 |
| 1 Dec 2026 | A hardware e-stop in the servo supply |
| 1 Dec 2026 | The RDK X5 is the main brain, with an online model and local models offline; the phone streams its mic and speaker over Wi-Fi |
| 28 Nov 2026 | MG90S servos, after a short switch to SG90 |
