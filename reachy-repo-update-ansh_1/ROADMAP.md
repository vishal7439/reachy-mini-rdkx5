# Roadmap: Reachy Mini on RDK X5

Version 2.2 · 2 December 2026 · Ansh Pal, with Vishal Bharti

This is the plan from today to the final demo for the **Robotics Dream Keeper Challenge 2026 Winter**. Winter submissions roll until **15 December 2026**, and all three stages must be complete by then. Each build phase ends with a check before the next one starts. The State columns are updated as work lands.

## Build phases

| Phase | Work | Done when | State |
|---|---|---|---|
| 0 · Design | MG90S version of Pollen's 3D parts, the phone app, the voice brain code | Fit and motion checks pass over 89 neck poses | Done |
| 1 · RDK X5 and RDK Studio | RDK OS 3.5.0, SSH, swap, the offline voice brain on the board | The board hears a spoken question and answers it out loud, offline | Done, 2 Dec |
| 2 · Electronics bench test | PCA9685 with 1, then 9 servos on I2C5; the IMU (found on I2C bus 0) | Every servo sweeps from the X5; live IMU values | Done, 2 Dec |
| 3 · Daemon and servo backend | Pollen's daemon on Python 3.12, a PCA9685 backend, per-servo calibration, e-stop wiring | `wake_up` plays on the real servos, and the e-stop cuts them | Mostly done, 2 Dec: `wake_up`, emotions and dances play on the bench servos. The e-stop button is still to buy |
| 4 · Print and assemble | Prints on the Bambu Lab A1 mini; neck, body and head assembly | The neck moves through its full range without binding | In progress |
| 5 · Bring it to life | Voice, emotions, dances and head sway together | A full conversation with moves | In progress: the brain drives the bench servos; "Hey Reachy" wake word and app controls added |
| 6 · Senses | Face tracking and gestures on the BPU, camera and IMU fusion | The head follows a face; gestures trigger moves | To do |
| 7 · Polish and share | Start at boot, benchmarks, video, write-up | Published on YouTube, Discord and the showcase PR | To do |

## Schedule

```mermaid
gantt
    title Reachy Mini on RDK X5, December 2026
    dateFormat YYYY-MM-DD
    axisFormat %d %b
    section Challenge
    Stage 1 evidence                 :done, s1, 2026-12-02, 1d
    Repo, posts and showcase PR      :s12, 2026-12-03, 1d
    Stage 3 final package            :s3, 2026-12-10, 3d
    Deadline                         :milestone, dl, 2026-12-15, 0d
    section Build
    RDK X5 and offline brain         :done, p1, 2026-12-02, 1d
    Print and assemble               :active, p4, 2026-12-01, 2026-12-08
    Online brain and service         :done, p1b, 2026-12-02, 1d
    Daemon, servo backend, e-stop    :active, p3, 2026-12-02, 4d
    ROS 2 nodes and BPU senses       :p56, 2026-12-06, 3d
    Fallback checkpoint              :milestone, m1, 2026-12-08, 0d
    Benchmarks and soak run          :p7a, 2026-12-09, 1d
    Video and submission             :p7b, 2026-12-11, 2d
    Buffer                           :buf, 2026-12-13, 3d
```

| Dates | Work | Phase | Done when | State |
|---|---|---|---|---|
| 1 Dec | Winter plan v2.0; start printing the large parts | 0, 4 | Plan written; printer running | Done |
| 2 Dec | RDK OS 3.5.0 flashed with RDK Studio; SSH; 4 GB swap; desktop turned off to free memory; llama.cpp built on the board; offline voice brain (Silero VAD, SenseVoice, Qwen2.5-3B, Piper) installed and tested; audio out through the board's 3.5 mm jack | 1 | The board answers spoken questions offline (timings in [PROPOSAL.md](PROPOSAL.md#measured-so-far)) | Done |
| 2 Dec | Stage 1 evidence: flash and SSH with `ping`; the IMX219 camera over MIPI through the ROS 2 `mipi_cam` node at 30 FPS; YOLOv8n on the BPU at 30 FPS with a 63 ms AI delay | 1 | Screenshots A, B and C | Done |
| 2–3 Dec | Public repository with README; Discord check-in and Stage 1 post; showcase PR | — | Tag `v0.1-stage1`; post permalink in the PR | In progress |
| 3 Dec | Stage 2: this roadmap, [PROPOSAL.md](PROPOSAL.md), [docs/architecture.md](docs/architecture.md) and [docs/engineering-plan.md](docs/engineering-plan.md) | — | Tag `v0.2-stage2`; Stage 2 post; showcase PR updated | In progress |
| 2 Dec | Online brain (Gemini Live) on the board; the brain and llama-server as systemd services; the phone app installed | 1 | The phone talks to the X5 online and offline | Done, 2 Dec. Online works until the free Gemini quota runs out; offline tested through the app |
| 2 Dec | IMU (I2C bus 0) and PCA9685 (I2C5) with a servo sweep; Pollen's daemon on Python 3.12 (uv) with the PCA9685 backend; the daemon as a systemd service | 2, 3 | `wake_up`, `goto_sleep` and emotions run on the bench servos | Done, 2 Dec |
| 2 Dec | Brain 0.2: "Hey Reachy" wake word, app control API and emergency stop; app 0.2 with the mode switch and a Controls tab | 5 | The brain answers only after "Hey Reachy"; every move can be started from the app | Brain done; app 0.2 phone test next |
| 4–5 Dec | Per-servo calibration; e-stop and OE wiring on the bench (after buying the button and a 5 V, 6 A supply) | 3 | The e-stop cuts the servos | To do |
| 5–7 Dec | Assemble the neck, body and head (X5, camera, IMU, fan); route the neck cables | 4 | The head reaches Pollen's poses without binding | To do |
| 6–8 Dec | ROS 2 nodes (imu, safety, motion bridge, voice bridge, behavior) with TROS perception; one launch file | 5, 6 | One launch starts everything; the head follows a face; gestures trigger moves | To do |
| 8 Dec, evening | Checkpoint: switch to the fallback head if face tracking does not work yet ([risk 1](docs/engineering-plan.md#top-five-risks)) | — | Decision recorded in this file | To do |
| 9 Dec | Benchmarks, 30-minute soak run, e-stop and recovery tests, full-stack memory test with the offline model ([risk 4](docs/engineering-plan.md#top-five-risks)) | 7 | `docs/benchmarks.md` filled; soak run passes | To do |
| 10 Dec | README Quick Start, `docs/technical.md`, LICENSE, NOTICE, pinned versions | 7 | A fresh clone builds and launches from the README; tag `v1.0-demo` | To do |
| 11 Dec | Record the demo video | 7 | Every shot recorded, including 30+ seconds of continuous AI | To do |
| 12 Dec | Edit and upload to YouTube; final community post; final showcase PR | 7 | All links public and listed in the PR | To do |
| 13–15 Dec | Buffer: fixes only, no new features | — | Everything submitted before the 15 December close | To do |

## Checkpoints

- **8 December, evening:** if the head does not follow a face under ROS 2 yet, the demo moves to the simpler fallback head (yaw and pitch servos, body yaw, antennas) with the same ROS 2 graph and brain.
- **9 December:** the full-stack memory test decides how the offline language model runs next to vision (see [risk 4](docs/engineering-plan.md#top-five-risks)).
- **13 December:** everything submitted; the last two days stay free for fixes.

## Decisions log

| Date | Decision |
|---|---|
| 2 Dec 2026 | The camera on the X5 is an IMX219 on the MIPI port (verified: I2C address 0x10, 1920×1080 at 30 FPS); perception uses its single stream |
| 2 Dec 2026 | Stage 1 AI task: YOLOv8n on the BPU through TROS `dnn_node_example` |
| 2 Dec 2026 | Offline language model: Qwen2.5-3B-Instruct (Q4_0) on llama.cpp, chosen over the 0.5B for answer quality |
| 2 Dec 2026 | The X5 runs without its desktop (`multi-user.target`) to free about 500 MiB of memory |
| 1 Dec 2026 | The clone is the Winter entry; all three stages are finished by 15 December |
| 1 Dec 2026 | ROS 2 Humble through TROS connects the modules; Pollen's daemon stays the motion layer behind a ROS 2 bridge |
| 1 Dec 2026 | BPU perception: `mono2d_body_detection` for people and faces, `hand_gesture_detection` for gestures |
| 1 Dec 2026 | TROS's web view keeps port 8000; Pollen's daemon moves to 8100 |
| 1 Dec 2026 | A hardware e-stop in the servo supply, plus a GPIO sense line and the PCA9685 OE pin for software stops |
| 1 Dec 2026 | The RDK X5 is the main brain: Gemini Live online, local models offline; the phone streams its mic and speaker over Wi-Fi |
| 28 Nov 2026 | MG90S servos, after a short switch to SG90 |
