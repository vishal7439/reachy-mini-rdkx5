#!/usr/bin/env python3
"""imu_node: the MPU-6500 in the head, read over I2C at rate_hz and published to ROS 2.

Publishes
  /reachy/imu        sensor_msgs/Imu           acceleration (m/s^2) and angular speed (rad/s),
                                               head frame: x forward, y left, z up (after axis_map)
  /reachy/head_tilt  geometry_msgs/Vector3Stamped  measured head roll (x) and pitch (y), radians,
                                               complementary filter, zeroed over the first
                                               zero_seconds (keep the head still at start)

Uses /dev/i2c-N directly (standard library only). Pitch + means looking down, like the daemon.
"""

from __future__ import annotations

import fcntl
import math
import os
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rclpy  # noqa: E402
from geometry_msgs.msg import Vector3Stamped  # noqa: E402
from rclpy.node import Node  # noqa: E402
from sensor_msgs.msg import Imu  # noqa: E402

I2C_SLAVE = 0x0703
G = 9.80665


class I2CDevice:
    def __init__(self, bus: int, address: int) -> None:
        self.fd = os.open(f"/dev/i2c-{bus}", os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, address)

    def write(self, reg: int, value: int) -> None:
        os.write(self.fd, bytes([reg, value & 0xFF]))

    def read(self, reg: int, n: int) -> bytes:
        os.write(self.fd, bytes([reg]))
        return os.read(self.fd, n)

    def close(self) -> None:
        os.close(self.fd)


def parse_axis_map(text: str):
    """'x,y,z' or e.g. '-y,x,z': which sensor axis (and sign) is head forward, left, up."""
    out = []
    for part in text.replace(" ", "").split(","):
        sign = -1.0 if part.startswith("-") else 1.0
        out.append((sign, "xyz".index(part.lstrip("+-"))))
    if len(out) != 3:
        raise ValueError("axis_map needs three axes, for example x,y,z")
    return out


class ImuNode(Node):
    def __init__(self) -> None:
        super().__init__("imu_node")
        bus = int(self.declare_parameter("bus", 0).value)
        addr = int(self.declare_parameter("address", 0x68).value)
        self.rate = float(self.declare_parameter("rate_hz", 100.0).value)
        self.frame = self.declare_parameter("frame_id", "imu_link").value
        self.zero_s = float(self.declare_parameter("zero_seconds", 2.0).value)
        self.alpha = float(self.declare_parameter("filter_alpha", 0.98).value)
        self.axes = parse_axis_map(self.declare_parameter("axis_map", "x,y,z").value)

        self.pub_imu = self.create_publisher(Imu, "/reachy/imu", 50)
        self.pub_tilt = self.create_publisher(Vector3Stamped, "/reachy/head_tilt", 50)

        self.dev = I2CDevice(bus, addr)
        who = self.dev.read(0x75, 1)[0]
        self.dev.write(0x6B, 0x00)      # wake up, internal clock
        time.sleep(0.05)
        self.dev.write(0x1A, 0x03)      # digital low-pass filter ~41 Hz
        self.dev.write(0x1B, 0x00)      # gyro +-250 deg/s
        self.dev.write(0x1C, 0x00)      # accel +-2 g
        self.get_logger().info(f"IMU on I2C bus {bus} at 0x{addr:02X}, WHO_AM_I 0x{who:02X}, "
                               f"{self.rate:.0f} Hz; keep the head still for {self.zero_s:.0f} s")
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def _map(self, v):
        return [s * v[i] for s, i in self.axes]

    def _loop(self) -> None:
        period = 1.0 / self.rate
        roll = pitch = 0.0
        zero_sum = [0.0, 0.0]
        zero_n = 0
        zero = None
        start = last = time.monotonic()
        errors = 0
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                raw = self.dev.read(0x3B, 14)
                errors = 0
            except OSError as e:
                errors += 1
                if errors in (1, 50) or errors % 500 == 0:
                    self.get_logger().error(f"IMU read failed ({e}); check the wires on I2C")
                self._stop.wait(0.1)
                continue
            ax, ay, az, _temp, gx, gy, gz = struct.unpack(">7h", raw)
            acc = self._map([ax / 16384.0 * G, ay / 16384.0 * G, az / 16384.0 * G])
            gyr = self._map([math.radians(gx / 131.0), math.radians(gy / 131.0), math.radians(gz / 131.0)])
            dt = max(1e-3, t0 - last)
            last = t0
            # tilt from gravity (pitch + = nose down) blended with the gyro
            pitch_acc = math.atan2(-acc[0], math.hypot(acc[1], acc[2]))
            roll_acc = math.atan2(acc[1], acc[2])
            roll = self.alpha * (roll + gyr[0] * dt) + (1 - self.alpha) * roll_acc
            pitch = self.alpha * (pitch + gyr[1] * dt) + (1 - self.alpha) * pitch_acc
            if zero is None:
                zero_sum[0] += roll_acc
                zero_sum[1] += pitch_acc
                zero_n += 1
                if t0 - start >= self.zero_s:
                    zero = (zero_sum[0] / zero_n, zero_sum[1] / zero_n)
                    roll, pitch = zero
                    self.get_logger().info(f"IMU zeroed: neutral roll {math.degrees(zero[0]):.1f} deg, "
                                           f"pitch {math.degrees(zero[1]):.1f} deg")
            stamp = self.get_clock().now().to_msg()
            m = Imu()
            m.header.stamp = stamp
            m.header.frame_id = self.frame
            m.orientation_covariance[0] = -1.0        # no orientation estimate in this message
            m.angular_velocity.x, m.angular_velocity.y, m.angular_velocity.z = gyr
            m.linear_acceleration.x, m.linear_acceleration.y, m.linear_acceleration.z = acc
            self.pub_imu.publish(m)
            if zero is not None:
                tm = Vector3Stamped()
                tm.header.stamp = stamp
                tm.header.frame_id = "head_neutral"
                tm.vector.x = roll - zero[0]
                tm.vector.y = pitch - zero[1]
                self.pub_tilt.publish(tm)
            self._stop.wait(max(0.0, period - (time.monotonic() - t0)))

    def destroy_node(self) -> None:
        self._stop.set()
        time.sleep(0.05)
        self.dev.close()
        super().destroy_node()


def main() -> None:
    rclpy.init()
    node = ImuNode()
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
