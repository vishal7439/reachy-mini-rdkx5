#!/usr/bin/env python3
"""brain_bridge: the voice brain's state, published to ROS 2.

Publishes (rate_hz)
  /reachy/brain_status  std_msgs/String  the brain's /status JSON (mode, talking, awake, estop, ...)
  /reachy/talking       std_msgs/Bool    a conversation is running
  /reachy/estop         std_msgs/Bool    the app's emergency stop is on

Reads PHONE_TOKEN from brain.env to ask the brain; the token itself is never published or logged.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rclpy  # noqa: E402
from rclpy.node import Node  # noqa: E402
from std_msgs.msg import Bool, String  # noqa: E402

from common import http_json, read_env_value  # noqa: E402


class BrainBridge(Node):
    def __init__(self) -> None:
        super().__init__("brain_bridge")
        self.url = self.declare_parameter("brain_url", "http://127.0.0.1:8765").value.rstrip("/")
        env_path = os.path.expanduser(self.declare_parameter(
            "brain_env", "/home/sunrise/reachy-mini-rdkx5/brain/brain.env").value)
        self.token = read_env_value(env_path, "PHONE_TOKEN")
        self.period = 1.0 / float(self.declare_parameter("rate_hz", 2.0).value)
        self.pub_status = self.create_publisher(String, "/reachy/brain_status", 10)
        self.pub_talking = self.create_publisher(Bool, "/reachy/talking", 10)
        self.pub_estop = self.create_publisher(Bool, "/reachy/estop", 10)
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()
        self.get_logger().info(f"Brain status from {self.url} "
                               f"(token {'found' if self.token else 'NOT found'})")

    def _loop(self) -> None:
        while not self._stop.is_set():
            t0 = time.monotonic()
            st = http_json("GET", self.url + "/status", token=self.token, timeout=1.0)
            if not isinstance(st, dict) or "error" in st and "brain" not in st:
                st = {"online": False}
            else:
                st = {"online": True, **{k: v for k, v in st.items() if k != "t"}}
            self.pub_status.publish(String(data=json.dumps(st)))
            self.pub_talking.publish(Bool(data=bool(st.get("talking"))))
            self.pub_estop.publish(Bool(data=bool(st.get("estop"))))
            self._stop.wait(max(0.0, self.period - (time.monotonic() - t0)))

    def destroy_node(self) -> None:
        self._stop.set()
        super().destroy_node()


def main() -> None:
    rclpy.init()
    node = BrainBridge()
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
