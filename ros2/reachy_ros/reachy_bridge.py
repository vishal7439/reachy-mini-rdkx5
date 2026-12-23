#!/usr/bin/env python3
"""reachy_bridge: ROS 2 <-> Reachy Mini daemon (the only program that drives the servos).

Subscribes
  /reachy/head_target   geometry_msgs/Vector3Stamped  head target, radians: x=roll, y=pitch, z=yaw
Publishes
  /reachy/joint_states  sensor_msgs/JointState        head roll/pitch/yaw, body yaw, antennas (rad)
  /reachy/head_offset   geometry_msgs/Vector3Stamped  what the voice brain adds to the head target
                                                      (nods, tilts, speech sway), radians: x, y, z
  /reachy/control_mode  std_msgs/String               "enabled", "disabled", ... ("offline" if no daemon)
  /reachy/move_running  std_msgs/Bool                 a daemon move (emotion, dance, goto) is playing
Services
  /reachy/emergency_stop  std_srvs/Trigger            servos limp now (same as the app's red button)

Head targets go to the daemon's /api/move/set_target at most send_rate_hz times a second. The
daemon ignores them while one of its own moves is playing, so the brain's moves always win.
"""

from __future__ import annotations

import math
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rclpy  # noqa: E402
from geometry_msgs.msg import Vector3Stamped  # noqa: E402
from rclpy.node import Node  # noqa: E402
from sensor_msgs.msg import JointState  # noqa: E402
from std_msgs.msg import Bool, String  # noqa: E402
from std_srvs.srv import Trigger  # noqa: E402

from common import http_json, read_env_value  # noqa: E402

JOINTS = ["head_roll", "head_pitch", "head_yaw", "body_yaw", "antenna_right", "antenna_left"]


class ReachyBridge(Node):
    def __init__(self) -> None:
        super().__init__("reachy_bridge")
        self.daemon = self.declare_parameter("daemon_url", "http://127.0.0.1:8100").value.rstrip("/")
        self.brain = self.declare_parameter("brain_url", "http://127.0.0.1:8765").value.rstrip("/")
        env_path = os.path.expanduser(self.declare_parameter(
            "brain_env", "/home/sunrise/reachy-mini-rdkx5/brain/brain.env").value)
        self.token = read_env_value(env_path, "PHONE_TOKEN")
        self.send_period = 1.0 / float(self.declare_parameter("send_rate_hz", 15.0).value)
        state_hz = float(self.declare_parameter("state_rate_hz", 10.0).value)
        self.target_timeout = float(self.declare_parameter("target_timeout_s", 0.5).value)

        self.pub_joints = self.create_publisher(JointState, "/reachy/joint_states", 10)
        self.pub_offset = self.create_publisher(Vector3Stamped, "/reachy/head_offset", 10)
        self.pub_mode = self.create_publisher(String, "/reachy/control_mode", 10)
        self.pub_moving = self.create_publisher(Bool, "/reachy/move_running", 10)
        self.create_subscription(Vector3Stamped, "/reachy/head_target", self._on_target, 10)
        self.create_service(Trigger, "/reachy/emergency_stop", self._on_estop)

        self._lock = threading.Lock()
        self._target = None            # (roll, pitch, yaw) radians
        self._target_time = 0.0
        self._sent = None
        self.ignored = 0
        self._stop = threading.Event()
        threading.Thread(target=self._send_loop, daemon=True).start()
        threading.Thread(target=self._state_loop, args=(1.0 / state_hz,), daemon=True).start()
        self.get_logger().info(f"Bridge to the daemon at {self.daemon} "
                               f"(brain token {'found' if self.token else 'NOT found'})")

    # ------------------------------------------------------------------ head targets
    def _on_target(self, msg: Vector3Stamped) -> None:
        with self._lock:
            self._target = (msg.vector.x, msg.vector.y, msg.vector.z)
            self._target_time = time.monotonic()

    def _send_loop(self) -> None:
        while not self._stop.is_set():
            start = time.monotonic()
            with self._lock:
                target, age = self._target, start - self._target_time
            if target is not None and age < self.target_timeout and target != self._sent:
                roll, pitch, yaw = target
                answer = http_json("POST", self.daemon + "/api/move/set_target", {
                    "target_head_pose": {"x": 0.0, "y": 0.0, "z": 0.0,
                                         "roll": roll, "pitch": pitch, "yaw": yaw}}, timeout=0.3)
                if answer is not None:
                    self._sent = target
                    if answer.get("status") == "ignored":
                        self.ignored += 1
            self._stop.wait(max(0.0, self.send_period - (time.monotonic() - start)))

    # ------------------------------------------------------------------ state
    def _state_loop(self, period: float) -> None:
        last_mode = None
        last_mode_pub = 0.0
        while not self._stop.is_set():
            start = time.monotonic()
            st = http_json("GET", self.daemon + "/api/state/full?with_control_mode=true&with_head_pose=true"
                           "&with_target_head_pose=true&with_body_yaw=true&with_antenna_positions=true",
                           timeout=0.5)
            mode = "offline" if st is None else str(st.get("control_mode") or "unknown")
            if st:
                hp = st.get("head_pose") or {}
                ant = st.get("antennas_position") or [0.0, 0.0]
                js = JointState()
                js.header.stamp = self.get_clock().now().to_msg()
                js.name = JOINTS
                js.position = [float(hp.get("roll", 0.0)), float(hp.get("pitch", 0.0)),
                               float(hp.get("yaw", 0.0)), float(st.get("body_yaw") or 0.0),
                               float(ant[0]), float(ant[1])]
                self.pub_joints.publish(js)
                target = st.get("target_head_pose")
                if target:
                    off = Vector3Stamped()
                    off.header.stamp = js.header.stamp
                    off.header.frame_id = "head_target"
                    off.vector.x, off.vector.y, off.vector.z = (
                        float(hp.get(axis, 0.0)) - float(target.get(axis, 0.0))
                        for axis in ("roll", "pitch", "yaw"))
                    self.pub_offset.publish(off)
            if mode != last_mode or start - last_mode_pub > 1.0:
                self.pub_mode.publish(String(data=mode))
                last_mode, last_mode_pub = mode, start
            running = http_json("GET", self.daemon + "/api/move/running", timeout=0.5)
            self.pub_moving.publish(Bool(data=bool(running)))
            self._stop.wait(max(0.0, period - (time.monotonic() - start)))

    # ------------------------------------------------------------------ emergency stop
    def _on_estop(self, request, response):
        limp = http_json("POST", self.daemon + "/api/motors/set_mode/disabled", timeout=1.0) is not None
        brain = http_json("POST", self.brain + "/action?name=emergency_stop", {}, token=self.token,
                          timeout=2.0)
        response.success = limp
        response.message = ("Servos limp" if limp else "Daemon did not answer: unplug the servo power!") + \
            ("; brain e-stop set" if brain and brain.get("ok") else "; brain not told")
        self.get_logger().warning(f"EMERGENCY STOP via ROS 2: {response.message}")
        return response

    def destroy_node(self) -> None:
        self._stop.set()
        super().destroy_node()


def main() -> None:
    rclpy.init()
    node = ReachyBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
