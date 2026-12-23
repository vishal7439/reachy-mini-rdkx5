#!/usr/bin/env python3
"""person_tracker: the head follows the nearest person seen by YOLOv8 on the BPU.

Subscribes
  <detection_topic>      ai_msgs/PerceptionTargets  YOLOv8 boxes (TROS dnn_node_example)
  /reachy/imu            sensor_msgs/Imu            head angular speed, for the motion gate
  /reachy/head_tilt      geometry_msgs/Vector3Stamped  measured head pitch (if use_imu_pitch)
  /reachy/joint_states   sensor_msgs/JointState     present head pose, to restart without a jump
  /reachy/head_offset    geometry_msgs/Vector3Stamped  the brain's own head movement, taken into account
  /reachy/control_mode   std_msgs/String            only tracks while the motors are "enabled"
  /reachy/move_running   std_msgs/Bool              pauses while an emotion, dance or goto plays
  /reachy/estop          std_msgs/Bool              pauses while the app's emergency stop is on
Publishes
  /reachy/head_target       geometry_msgs/Vector3Stamped  radians: x=roll, y=pitch, z=yaw
  /reachy/tracking_status   std_msgs/String  JSON: state, fps, angles, skipped frames (2 Hz)
Services
  /reachy/tracking/enable   std_srvs/SetBool  switch tracking on or off

See common.TrackerCore for the timing and IMU fusion.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rclpy  # noqa: E402
from ai_msgs.msg import PerceptionTargets  # noqa: E402
from geometry_msgs.msg import Vector3Stamped  # noqa: E402
from rclpy.node import Node  # noqa: E402
from rclpy.qos import qos_profile_sensor_data  # noqa: E402
from sensor_msgs.msg import Imu, JointState  # noqa: E402
from std_msgs.msg import Bool, String  # noqa: E402
from std_srvs.srv import SetBool  # noqa: E402

from common import TRACKER_DEFAULTS, TrackerCore, best_person  # noqa: E402


def stamp_s(stamp) -> float:
    return stamp.sec + stamp.nanosec * 1e-9


class PersonTracker(Node):
    def __init__(self) -> None:
        super().__init__("person_tracker")
        p = {k: self.declare_parameter(k, v).value for k, v in TRACKER_DEFAULTS.items()}
        topic = self.declare_parameter("detection_topic", "/hobot_dnn_detection").value
        self.enabled = bool(self.declare_parameter("enabled", True).value)
        self.p = p
        self.core = TrackerCore(p)
        self.mode = "unknown"
        self.moving = False
        self.estop = False
        self.present = (0.0, 0.0)          # present head yaw, pitch (deg)
        self.offset = (0.0, 0.0)           # the part of it that the voice brain adds
        self.det_times = []

        self.pub_target = self.create_publisher(Vector3Stamped, "/reachy/head_target", 10)
        self.pub_status = self.create_publisher(String, "/reachy/tracking_status", 10)
        self.create_subscription(PerceptionTargets, topic, self._on_det, qos_profile_sensor_data)
        self.create_subscription(Imu, "/reachy/imu", self._on_imu, 50)
        self.create_subscription(Vector3Stamped, "/reachy/head_tilt", self._on_tilt, 50)
        self.create_subscription(JointState, "/reachy/joint_states", self._on_joints, 10)
        self.create_subscription(Vector3Stamped, "/reachy/head_offset", self._on_offset, 10)
        self.create_subscription(String, "/reachy/control_mode", self._on_mode, 10)
        self.create_subscription(Bool, "/reachy/move_running", self._on_moving, 10)
        self.create_subscription(Bool, "/reachy/estop", self._on_estop, 10)
        self.create_service(SetBool, "/reachy/tracking/enable", self._on_enable)
        self.dt = 1.0 / float(p["rate_hz"])
        self.create_timer(self.dt, self._tick)
        self.create_timer(0.5, self._publish_status)
        self.get_logger().info(f"Tracking '{p['target_class']}' from {topic} "
                               f"({p['image_width']}x{p['image_height']}, FOV {p['hfov_deg']}x{p['vfov_deg']} deg)")

    # ------------------------------------------------------------------ inputs
    def _on_det(self, msg: PerceptionTargets) -> None:
        now = time.time()
        self.det_times = [t for t in self.det_times if now - t < 2.0] + [now]
        box = best_person(msg.targets, self.p["target_class"], self.p["min_confidence"])
        self.core.on_detection(stamp_s(msg.header.stamp), box, now)

    def _on_imu(self, msg: Imu) -> None:
        w = msg.angular_velocity
        self.core.add_gyro(stamp_s(msg.header.stamp), math.degrees(math.sqrt(w.x * w.x + w.y * w.y + w.z * w.z)))

    def _on_tilt(self, msg: Vector3Stamped) -> None:
        self.core.add_tilt(stamp_s(msg.header.stamp), math.degrees(msg.vector.y))

    def _on_joints(self, msg: JointState) -> None:
        pos = dict(zip(msg.name, msg.position))
        self.present = (math.degrees(pos.get("head_yaw", 0.0)), math.degrees(pos.get("head_pitch", 0.0)))

    def _on_offset(self, msg: Vector3Stamped) -> None:
        self.offset = (math.degrees(msg.vector.z), math.degrees(msg.vector.y))
        self.core.add_offset(stamp_s(msg.header.stamp), *self.offset)

    def _on_mode(self, msg: String) -> None:
        self.mode = msg.data

    def _on_moving(self, msg: Bool) -> None:
        self.moving = msg.data

    def _on_estop(self, msg: Bool) -> None:
        self.estop = msg.data

    def _on_enable(self, request, response):
        self.enabled = bool(request.data)
        response.success = True
        response.message = "Tracking on" if self.enabled else "Tracking off"
        self.get_logger().info(response.message)
        return response

    # ------------------------------------------------------------------ loop
    def _pause_reason(self) -> str:
        if not self.enabled:
            return "switched off"
        if self.estop:
            return "emergency stop"
        if self.mode != "enabled":
            return f"motors {self.mode}"
        if self.moving:
            return "a move is playing"
        return ""

    def _tick(self) -> None:
        reason = self._pause_reason()
        if reason:
            self.core.pause(reason)
            return
        self.core.resume(self.present[0] - self.offset[0], self.present[1] - self.offset[1])
        out = self.core.tick(time.time(), self.dt)
        if out is None:
            return
        yaw, pitch = out
        m = Vector3Stamped()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id = "head_neutral"
        m.vector.x = 0.0
        m.vector.y = math.radians(pitch)
        m.vector.z = math.radians(yaw)
        self.pub_target.publish(m)

    def _publish_status(self) -> None:
        now = time.time()
        fps = len([t for t in self.det_times if now - t < 1.0])
        st = {"state": self.core.state, "reason": self.core.paused_reason, "detections_fps": fps,
              "person_seen_s_ago": round(now - self.core.last_seen, 1) if self.core.last_seen > 0 else None,
              "yaw_deg": round(self.core.yaw, 1), "pitch_deg": round(self.core.pitch, 1),
              "frames_used": self.core.used, "frames_skipped_head_moving": self.core.skipped_motion}
        self.pub_status.publish(String(data=json.dumps(st)))


def main() -> None:
    rclpy.init()
    node = PersonTracker()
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
