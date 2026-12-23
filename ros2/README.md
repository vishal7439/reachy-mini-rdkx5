# Reachy Mini on RDK X5: ROS 2 layer (0.2)

This folder adds ROS 2 to the robot without changing what already works. The servo daemon stays
the only program that drives the servos, and the voice brain keeps running as before. The ROS 2
nodes are plain Python files run with `python3`, so there is nothing to build (no `colcon`).

What it does: the IMX219 camera feeds YOLOv8n on the X5's BPU, and the head follows the nearest
person while the voice brain listens and talks at the same time.

## Graph

```
mipi_cam ──/image (shared mem)──► dnn_node_example (YOLOv8n, BPU) ──/hobot_dnn_detection──┐
                                                                                         ▼
imu_node ──/reachy/imu, /reachy/head_tilt──────────────────────────────────────► person_tracker
brain_bridge ──/reachy/brain_status, /reachy/talking, /reachy/estop ──────────────────► │
reachy_bridge ──/reachy/joint_states, head_offset, control_mode, move_running ────────► │
                                                                                         ▼
reachy_bridge ◄─────────────────────────────── /reachy/head_target ─────────────────────┘
      │ HTTP /api/move/set_target (15 Hz)
      ▼
Reachy Mini daemon (port 8100) ──► PCA9685 ──► 9 × MG90S
```

| Node | File | Job |
|---|---|---|
| `mipi_cam`, `dnn_node_example`, `websocket` | D-Robotics TROS | Camera, YOLOv8n on the BPU, browser view on port 8000 |
| `reachy_bridge` | `reachy_ros/reachy_bridge.py` | ROS 2 to the servo daemon, robot state out, emergency stop service |
| `imu_node` | `reachy_ros/imu_node.py` | MPU-6500 in the head at 100 Hz over I2C bus 0 |
| `brain_bridge` | `reachy_ros/brain_bridge.py` | The voice brain's state (talking, mode, e-stop) |
| `person_tracker` | `reachy_ros/person_tracker.py` | Turns YOLO person boxes into head targets |

## Topics and services

| Name | Type | From → to |
|---|---|---|
| `/hobot_dnn_detection` | `ai_msgs/PerceptionTargets` | YOLOv8 → tracker |
| `/reachy/head_target` | `geometry_msgs/Vector3Stamped` (rad: x roll, y pitch, z yaw) | tracker → bridge |
| `/reachy/joint_states` | `sensor_msgs/JointState` | bridge → all |
| `/reachy/head_offset` | `geometry_msgs/Vector3Stamped` (rad: x roll, y pitch, z yaw) | bridge → tracker: what the voice brain adds to the head target |
| `/reachy/control_mode` | `std_msgs/String` (`enabled`, `disabled`, `offline`) | bridge → tracker |
| `/reachy/move_running` | `std_msgs/Bool` | bridge → tracker |
| `/reachy/imu` | `sensor_msgs/Imu` (100 Hz) | IMU → tracker |
| `/reachy/head_tilt` | `geometry_msgs/Vector3Stamped` (rad: x roll, y pitch) | IMU → tracker |
| `/reachy/brain_status` | `std_msgs/String` (JSON) | brain bridge → all |
| `/reachy/talking`, `/reachy/estop` | `std_msgs/Bool` | brain bridge → tracker |
| `/reachy/tracking_status` | `std_msgs/String` (JSON, 2 Hz) | tracker → you |
| `/reachy/emergency_stop` | service `std_srvs/Trigger` | servos limp, brain e-stop on |
| `/reachy/tracking/enable` | service `std_srvs/SetBool` | tracking on or off |

Angles follow the daemon: yaw positive turns left, pitch positive looks down.

## Quick start

Needs: the three services running (`reachy-daemon`, `llama-server`, `reachy-brain`), the IMX219 on
a MIPI port, TROS Humble in `/opt/tros/humble`. Run as root in the RDK Studio terminal.

The easy way, from the repository's main folder: `./robot.sh start tracking`, and `./robot.sh stop`. By hand:

```bash
cd /home/sunrise/reachy-mini-rdkx5/ros2
./start_tracking.sh                      # camera + YOLOv8 + all nodes; the head follows you
./start_tracking.sh with_tracker:=false  # everything except head tracking (nothing moves)
```

Watch it: open `http://<X5 IP>:8000` for the camera with boxes, and in a second terminal:

```bash
source /opt/tros/humble/setup.bash
ros2 topic hz /hobot_dnn_detection              # YOLO detections per second
ros2 topic echo /reachy/tracking_status         # tracking state, angles, skipped frames
ros2 topic hz /reachy/imu                       # about 100 Hz
```

Stop: `Ctrl+C` in the first terminal, or `./stop_tracking.sh`. The daemon and brain keep running.

**With one terminal:** run it in the background with its messages in a log file, then check it in the same terminal:

```bash
nohup ./start_tracking.sh > /tmp/reachy_ros.log 2>&1 < /dev/null &
sleep 25
source /opt/tros/humble/setup.bash
timeout 5 ros2 topic echo --once /reachy/tracking_status
grep -aiE "error|fail|exception|traceback" /tmp/reachy_ros.log   # problems, if any
./stop_tracking.sh
```

Start it only once: a second start runs a second pipeline. Run `./stop_tracking.sh` first.

## Benchmark

`./benchmark.sh` measures YOLOv8n alone on the BPU (`hrt_model_exec perf`), then the full pipeline with
head tracking, then the same during a voice conversation. It guides you in the terminal (parts 2 and 3
move the head), takes about 3 minutes and writes `bench/<date-time>/results.md` with the raw outputs
beside it. It only reads measurements. The results of 11 December 2026 are in
[docs/benchmark.md](../docs/benchmark.md).

| File | Job |
|---|---|
| `benchmark.sh` | Runs the four measurements and prints the report |
| `tools/bench_tools.py` | Finds the model file, collects topic and system figures, writes the report |

## Safety

- Tracking range is limited to ±35° yaw, 20° up and 15° down, at 60°/s at most (`config/reachy_ros.yaml`).
- The tracker sends nothing while the motors are off, while the app's emergency stop is on, while
  a move (emotion, dance, wake-up, sleep) is playing, or when switched off. Sleep cuts the torque at
  the end, so a sleeping robot is never lifted.
- After 3 s with nobody in view the head returns to centre at 15°/s, then the tracker goes quiet.
- Emergency stop, any of: the hardware e-stop button in the servo 5 V supply (always works, even if
  software hangs); the app's red button; `ros2 service call /reachy/emergency_stop std_srvs/srv/Trigger`.
- Releasing the hardware button: the software cannot see it, so first press the app's EMERGENCY STOP
  (or call the service), then release the button, then press Wake up. Otherwise the servos jump to the
  last commanded pose when power returns.
- After an emergency stop, the voice brain and the tracker move nothing until **Wake up**.
- Tracking off without stopping anything: `ros2 service call /reachy/tracking/enable std_srvs/srv/SetBool "{data: false}"`.

## Timing and sensor fusion

| Stream | Rate | Clock |
|---|---|---|
| Camera frames (`mipi_frame_ts_type: realtime`) | 30 Hz | wall clock at capture |
| YOLOv8 detections (header = frame stamp) | 30 Hz, about 51 ms behind (measured 11 Dec 2026) | same |
| IMU samples | 100 Hz | wall clock at read |
| Head commands | 15 Hz | wall clock |

For every detection the tracker uses the camera frame's own timestamp:

1. **Motion gate:** it takes the largest IMU angular speed within ±30 ms of the frame. If the head
   was turning faster than 40°/s, the frame is skipped (blurred, and the head pose is uncertain).
2. **Pose at capture:** it looks up the head pose commanded 80 ms before the frame (servo lag), which
   is where the head actually was when the frame was taken, and adds the person's angle in the image
   to that pose. This removes the detection delay (about 51 ms) from the control loop, so the head does not
   overshoot.
3. **The robot's own movement (0.2):** while you talk with the robot, the voice brain adds nods, tilts and
   speech sway on top of the head target. The bridge publishes that part as `/reachy/head_offset`, and the
   tracker adds it before it works out where you are. Without it, the tracker chased the robot's own sway:
   in a test against Pollen's daemon, the head swung 34° from side to side while it talked, instead of 26°.
4. **Measured pitch (optional):** with `use_imu_pitch: true`, the IMU's measured head pitch at the frame
   time replaces the commanded pitch. Turn it on after checking the axis map (see Calibration).

The count of skipped frames is in `/reachy/tracking_status` (`frames_skipped_head_moving`).

## Calibration

- **Camera direction:** if the head turns away from you, set `flip_x: true`; if it nods the wrong way,
  `flip_y: true` (the camera board can be mounted either way up).
- **Field of view:** `hfov_deg`/`vfov_deg` default to 40°/24°, an estimate for the IMX219's 1080p mode.
  Too small a value makes the head move less than needed (slow, never overshoots); too large makes it
  overshoot. Stand at the edge of the image: the head should end up pointing at you in one smooth move.
- **IMU axes:** start with the head still (the IMU zeroes itself over 2 s). Then
  `ros2 topic echo /reachy/head_tilt` and press Head Down in the app: `y` should grow positive. If a
  different value moves, change `axis_map` (for example `-y,x,z`) until pitch is `y` and positive is
  down, then set `use_imu_pitch: true`.

## Known issues

- One camera only (port index 1); the second eye mount is empty.
- The software cannot see the hardware e-stop button (no sense line yet); see Safety for how to release it.
- When stopped, `mipi_cam` and `dnn_node_example` may print "process has died" (exit codes -6 and -7).
  It happens only after the stop signal and does no harm.
- `mipi_cam` warns "get camera calibration parameters failed": there is no lens-calibration file, and
  tracking does not need one.
- Starting twice runs two pipelines (detections at about 60 per second). Stop first.
- Fixed on 11 Dec 2026: `start_tracking.sh` picked YOLOv8's segmentation config (it sorts first); it now
  skips segmentation, pose, OBB and classification configs.
- MG90S servos have no position feedback, so `/reachy/joint_states` reports the daemon's present
  target, not a measured angle.
- If the daemon restarts, the bridge reconnects by itself within a second; the tracker pauses until
  the motors report `enabled` again.

## Recovery

| Problem | Fix |
|---|---|
| `start_tracking.sh` says the YOLOv8 config is missing | `find /opt/tros/humble -iname 'yolov8*workconfig*.json'` and check TROS is installed |
| No detections (`ros2 topic hz /hobot_dnn_detection` silent) | Check the camera with `/home/sunrise/camtest/camtest.py`; stop other camera programs |
| Head does not move | `ros2 topic echo /reachy/tracking_status`: the `reason` says why (motors off, e-stop, move playing) |
| Bridge says token NOT found | `brain/brain.env` must contain `PHONE_TOKEN=` |
| IMU read failed | The IMU is on bus 0 (pins 27 and 28); check with `i2cget -y 0 0x68 0x75` (0x74) and `bus: 0` in `config/reachy_ros.yaml` |
| Detections at about 60 per second | Two pipelines are running: `./stop_tracking.sh`, then start once |
| "process has died" after stopping | Harmless if the log shows `SIGINT` first: `grep -anE "SIGINT\|has died" /tmp/reachy_ros.log` |
| Anything stuck | `./robot.sh recover` in the main folder |
