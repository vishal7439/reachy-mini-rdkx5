# Benchmark: Reachy Mini replica on the RDK X5

Measured on 11 December 2026 on the assembled robot: **D-Robotics RDK X5 V1.0** (4 GB), Ubuntu 22.04.5 LTS, RDK OS 3.5.0, TROS Humble. Every number below, except the [reply times](#reply-time-in-a-conversation), comes from one run of [`ros2/benchmark.sh`](../ros2/benchmark.sh), which prints this report and keeps the raw outputs (`perf_*.txt`, `model_info.txt`, `hrut_somstatus.txt`, `*.json`) in `ros2/bench/<date-time>/` on the board. The terminal output of the run is in [evidence/benchmark-2026-12-11.txt](evidence/benchmark-2026-12-11.txt).

The robot ran voice brain 0.2 and ROS 2 layer 0.1 on that day. The model, the camera pipeline and the runtime have not changed since.

**What was measured**
- **Idle:** 5 s with only the robot's services running (servo daemon, voice brain, `llama-server`).
- **Part 1:** the YOLOv8n model alone on the BPU, 200 frames, with D-Robotics' `hrt_model_exec perf`.
- **Part 2:** 30 s of the full vision pipeline with head tracking on: camera, YOLOv8n on the BPU, the four ROS 2 nodes and the servo daemon.
- **Part 3:** 30 s of part 2 while a voice conversation ran at the same time (the second workload).

## Model and runtime

| Item | Value |
|---|---|
| Model | `yolov8n_640x640_nv12`: YOLOv8n, COCO 80 classes; the tracker uses `person` |
| Model file | `/opt/hobot/model/x5/basic/yolov8_640x640_nv12.bin` (compiled for the BPU) |
| Runtime | TROS Humble `dnn_node_example` (hobot_dnn on the BPU); standalone test with `hrt_model_exec perf` |
| Camera stream | IMX219 over MIPI, 480 × 272 NV12, 30 FPS |
| Model input | 640 × 640 NV12 |
| Packages | `hobot-dnn 3.0.4-20260409110123`; `tros-humble-dnn-node-example 2.6.1-jammy.20260312.112442`; `tros-humble-mipi-cam 2.5.2-jammy.20260401.111754` |

## Results

| Test | FPS | BPU inference, ms (median / p95) | Frame → result, ms (median / p95) | CPU, all 8 cores | BPU load | Max temp |
|---|---|---|---|---|---|---|
| 1. YOLOv8n alone, 1 thread (`hrt_model_exec`) | 140.3 | 7.1 (average) | — | — | — | — |
| 1. YOLOv8n alone, 2 threads (`hrt_model_exec`) | 265.6 | 7.5 (average) | — | — | — | — |
| Idle: robot services on, no ROS 2 pipeline | — | — | — | 6.0 % | 0.0 % | 55.2 °C |
| 2. Camera + YOLOv8n on the BPU + head tracking | 30.5 | 6.0 / 7.0 | 48 / 52 | 30.3 % | 11.0 % | 60.3 °C |
| 3. Part 2 + the voice brain in a conversation | 30.4 | 7.0 / 7.0 | 48 / 53 | 35.5 % | 11.3 % | 61.9 °C |

In parts 2 and 3 the FPS is capped by the camera's 30 FPS: the BPU finishes each frame long before the next one arrives. CPU is the busy share of all cores. BPU load is `/sys/devices/system/bpu/bpu0/ratio`, sampled once per second.

## Time per stage (ms, median / p95)

| Stage | Part 2 | Part 3 |
|---|---|---|
| Camera frame → YOLO node | 34.0 / 39.0 | 35.0 / 39.0 |
| Preprocess (resize to model input) | 2.0 / 3.0 | 2.0 / 3.0 |
| BPU inference | 6.0 / 7.0 | 7.0 / 7.0 |
| Output parse | 0.0 / 0.0 | 0.0 / 0.0 |
| Postprocess (boxes, NMS) | 3.0 / 4.0 | 3.0 / 4.0 |
| Whole YOLO pipeline (frame → result) | 48.0 / 52.0 | 48.0 / 53.0 |
| Frame → detection received by the tracker | 50.5 / 55.1 | 50.8 / 56.1 |

Stage times come from the `perfs` list that `dnn_node_example` attaches to every detection message; the last row uses the camera timestamp in each message header.

## CPU and memory per workload

CPU is shown as % of one core (100 % = one full core), as `top` shows it.

| Process | Idle: CPU / RAM | Part 2: CPU / RAM | Part 3: CPU / RAM |
|---|---|---|---|
| YOLOv8n node (dnn_node_example) | not running | 38 % / 32 MB | 39 % / 33 MB |
| Camera (mipi_cam) | not running | 2 % / 22 MB | 2 % / 24 MB |
| Video encoder + web view | not running | 10 % / 34 MB | 10 % / 36 MB |
| Reachy ROS 2 nodes (4 Python nodes) | not running | 104 % / 122 MB | 106 % / 122 MB |
| ros2 launch | not running | 0 % / 8 MB | 0 % / 8 MB |
| Voice brain (reachy_brain) | 8 % / 569 MB | 4 % / 467 MB | 35 % / 480 MB |
| Servo daemon (reachy_mini) | 28 % / 119 MB | 31 % / 104 MB | 38 % / 111 MB |
| Offline LLM (llama-server) | 0 % / 1857 MB | 0 % / 1782 MB | 0 % / 1778 MB |
| Whole board, RAM in use | 2948 of 3062 MB | 2938 of 3062 MB | 2928 of 3062 MB |

## Two workloads at once

- **Part 2:** a person was detected in 18 % of frames; the tracker was `tracking` 13 % of the time; the voice brain was in a conversation 0 % of the time (brain states seen: idle).
- **Part 3:** a person was detected in 43 % of frames; the tracker was `tracking` 8 % of the time; the voice brain was in a conversation 57 % of the time (brain states seen: idle, offline).

## Reply time in a conversation

Measured on 23 December 2026 from the brain's own log, during normal conversations. The total runs from your last word to the robot's first sound. It includes the 0.35 s pause that tells the robot that you have finished.

| Who writes the reply | Replies | Total, s (median, range) | Speech to text, s | First words, s | Voice, s |
|---|---|---|---|---|---|
| Groq `openai/gpt-oss-20b`, online | 12 | **2.0** (1.5–3.2) | 0.35 | 0.66 | 0.61 |
| The last 6 of these: brain 0.5, after head tracking was started | 6 | 2.2 (1.5–3.2) | 0.44 | 0.72 | 0.61 |
| Qwen2.5-3B on the X5, offline | 4 | **7.9** (5.7–10.0) | 0.36 | 6.34 | 0.61 |

The three steps are medians, so they do not add up exactly to the total. Every reply is listed in [evidence/reply-times-2026-12-23.txt](evidence/reply-times-2026-12-23.txt).

## BPU-path proof

- `hrt_model_exec perf` ran `yolov8_640x640_nv12.bin` on the BPU: 7.1 ms average latency, 140.3 FPS with one thread (`perf_1thread.txt`; model details in `model_info.txt`).
- The running YOLO node has the BPU runtime loaded: `libcnn_intf.so.1.3.6`, `libdnn.so`, `libdnn_node.so`, `libdnn_node_example_component.so`, `libhbrt_bayes_aarch64.so`.
- It holds these device files open: `/dev/bpu`, `/dev/bpu_core0`, `/dev/ion`.
- BPU load went from 0.0 % at idle to 11.0 % while the pipeline ran.
- `hrut_somstatus` snapshot taken during part 2: `hrut_somstatus.txt`.

## Notes

- **Camera-limited:** in parts 2 and 3 the pipeline runs at the camera's 30 FPS. The model alone reaches 140 FPS on one thread, and the BPU load averaged only 11 %, so it has room for more models.
- **Where the time goes:** of the 48 ms from frame to result, about 34 ms is the camera path before the YOLO node receives the frame; preprocessing, BPU inference and postprocessing take about 12 ms together. The tracker removes this delay from its control loop by using each frame's capture timestamp ([technical guide, section 7](technical-guide.md#7-timing-and-sensor-fusion)).
- **The second workload:** in part 3 the brain ran in offline mode, because the quota of its online model at the time (Gemini Live) had run out that day. Its speech pipeline (wake word, voice activity detection, speech recognition and voice) ran on the CPU next to the vision pipeline, and detection stayed at 30.4 FPS. `llama-server` did not generate a reply during the 30 s window, so its CPU stays at 0 %.
- **Tracking share:** the "Two workloads at once" lines count how often a person was in view and how often the tracker was moving the head. They depend on where the person stood during the test, not on performance.
- **Memory:** about 2.9 of 3.0 GiB was in use, mostly by `llama-server` (1.8 GB). The 4 GB swap file covered the rest, and no process was killed ([known issue 2](technical-guide.md#9-known-issues)).

## Run it again

On the robot, as root, with the three services running:

```bash
cd /home/sunrise/reachy-mini-rdkx5/ros2
./benchmark.sh
```

Parts 2 and 3 move the head: press **Wake up** in the app first, and keep the hardware e-stop button within reach. The run takes about 3 minutes. `BENCH_SECONDS=60 ./benchmark.sh` makes parts 2 and 3 last 60 s each.
