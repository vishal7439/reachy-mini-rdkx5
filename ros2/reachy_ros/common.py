"""Shared helpers for the Reachy Mini ROS 2 nodes (standard library only, no extra installs).

The tracking maths lives here as plain functions so it can be tested without ROS.
"""

from __future__ import annotations

import bisect
import json
import math
import urllib.error
import urllib.request
from typing import Any, Optional, Tuple


# ---------------------------------------------------------------------------------------- HTTP

def http_json(method: str, url: str, body: Optional[dict] = None, token: str = "",
              timeout: float = 1.0) -> Optional[Any]:
    """One JSON request. Returns the decoded answer, or None if the server did not answer.

    No Origin header is sent, so the daemon's cross-origin guard lets it through like Pollen's SDK.
    """
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if not raw:
        return {}
    try:
        return json.loads(raw.decode())
    except ValueError:
        return {"raw": raw.decode(errors="replace")}


def read_env_value(path: str, key: str) -> str:
    """Reads KEY=value from an env file such as brain/brain.env. Never logs the value."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith(key + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


# ---------------------------------------------------------------------------------------- maths

def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def pixel_to_angles(u: float, v: float, width: int, height: int, hfov_deg: float, vfov_deg: float,
                    flip_x: bool = False, flip_y: bool = False) -> Tuple[float, float]:
    """Angle of a pixel from the image centre, as (yaw, pitch) in degrees in the robot's convention.

    Yaw is positive to the robot's left; pitch is positive looking down. A person to the right
    of the image centre gives a negative yaw (turn right); lower in the image gives a positive
    pitch (look down). Uses a pinhole model, so it stays right near the image edges.
    """
    nx = (u - width / 2.0) / (width / 2.0)        # -1 .. 1, right is +
    ny = (v - height / 2.0) / (height / 2.0)      # -1 .. 1, down is +
    if flip_x:
        nx = -nx
    if flip_y:
        ny = -ny
    yaw = -math.degrees(math.atan(nx * math.tan(math.radians(hfov_deg / 2.0))))
    pitch = math.degrees(math.atan(ny * math.tan(math.radians(vfov_deg / 2.0))))
    return yaw, pitch


def aim_point(x: float, y: float, w: float, h: float, head_fraction: float) -> Tuple[float, float]:
    """Point to look at inside a person box: horizontal centre, head_fraction down from the top."""
    return x + w / 2.0, y + h * head_fraction


def step_towards(current: float, target: float, max_step: float) -> float:
    d = target - current
    if abs(d) <= max_step:
        return target
    return current + math.copysign(max_step, d)


class History:
    """Time-stamped samples (time in seconds), kept for a few seconds, looked up by time."""

    def __init__(self, keep_s: float = 3.0) -> None:
        self.keep_s = keep_s
        self.t: list = []
        self.v: list = []

    def add(self, t: float, value: Any) -> None:
        if self.t and t < self.t[-1]:      # clock went back: start again
            self.t.clear()
            self.v.clear()
        self.t.append(t)
        self.v.append(value)
        cut = bisect.bisect_left(self.t, t - self.keep_s)
        if cut:
            del self.t[:cut]
            del self.v[:cut]

    def nearest(self, t: float, max_gap_s: float) -> Optional[Any]:
        """Sample closest in time to t, or None if none is within max_gap_s."""
        if not self.t:
            return None
        i = bisect.bisect_left(self.t, t)
        best = None
        best_gap = max_gap_s
        for j in (i - 1, i):
            if 0 <= j < len(self.t):
                gap = abs(self.t[j] - t)
                if gap <= best_gap:
                    best, best_gap = self.v[j], gap
        return best

    def between(self, t: float, max_gap_s: float) -> Optional[Tuple[float, ...]]:
        """Value at time t, on the straight line between the samples (tuples) before and after it."""
        i = bisect.bisect_left(self.t, t)
        if 0 < i < len(self.t) and self.t[i] - self.t[i - 1] <= max_gap_s:
            t0, t1, a, b = self.t[i - 1], self.t[i], self.v[i - 1], self.v[i]
            k = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
            return tuple(x + k * (y - x) for x, y in zip(a, b))
        return self.nearest(t, max_gap_s)

    def max_between(self, t0: float, t1: float, default: Optional[float] = None) -> Optional[float]:
        lo = bisect.bisect_left(self.t, t0)
        hi = bisect.bisect_right(self.t, t1)
        vals = self.v[lo:hi]
        return max(vals) if vals else default


def best_person(targets, target_type: str, min_confidence: float):
    """Largest box of the wanted type in an ai_msgs/PerceptionTargets message, or None.

    Returns (x, y, w, h, confidence).
    """
    best = None
    best_area = 0.0
    for t in targets:
        for roi in t.rois:
            kind = roi.type or t.type
            if kind != target_type or roi.confidence < min_confidence:
                continue
            r = roi.rect
            area = float(r.width) * float(r.height)
            if area > best_area:
                best_area = area
                best = (float(r.x_offset), float(r.y_offset), float(r.width), float(r.height),
                        float(roi.confidence))
    return best


def rpy_to_quaternion(roll: float, pitch: float, yaw: float) -> Tuple[float, float, float, float]:
    """Radians in, (x, y, z, w) out, same 'xyz' extrinsic order as the daemon's XYZRPYPose."""
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return (sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy,
            cr * cp * cy + sr * sp * sy)


# ---------------------------------------------------------------------------------------- tracker

class TrackerCore:
    """Person tracking logic, independent of ROS so it can be tested on any computer.

    Angles are degrees in the robot convention (yaw + = left, pitch + = looking down).

    Timing and sensor fusion: each detection carries the camera frame's timestamp. The tracker
    looks up (1) the IMU angular speed around that moment and skips frames taken while the head
    was turning fast (blurred, uncertain pose), and (2) the head pose that was commanded
    servo_lag_s before the frame, which is where the head really was when the frame was taken.
    With use_imu_pitch, the measured head pitch from the IMU replaces the commanded pitch.

    The voice brain moves the head too (nods, tilts, speech sway), on top of the commanded pose.
    The bridge reports that movement as an offset. The tracker adds it when it works out where the
    person is, so it neither fights the brain's movement nor turns away from the person because of it.
    """

    def __init__(self, p: dict) -> None:
        self.p = p
        self.yaw = 0.0                 # last commanded head angles
        self.pitch = 0.0
        self.goal_yaw = 0.0
        self.goal_pitch = 0.0
        self.last_seen = -1e9          # wall time a person was last seen
        self.active = False            # sending targets (tracking or returning to centre)
        self.returning = False
        self.paused_reason = "starting"
        self.cmd_hist = History(3.0)   # (yaw, pitch) commanded
        self.gyro_hist = History(3.0)  # head angular speed, deg/s
        self.tilt_hist = History(3.0)  # measured head pitch, deg
        self.offset_hist = History(3.0)  # (yaw, pitch) the brain adds to the commanded pose, deg
        self.skipped_motion = 0
        self.used = 0

    # -- inputs
    def add_gyro(self, t: float, dps: float) -> None:
        self.gyro_hist.add(t, dps)

    def add_tilt(self, t: float, pitch_deg: float) -> None:
        self.tilt_hist.add(t, pitch_deg)

    def add_offset(self, t: float, yaw_deg: float, pitch_deg: float) -> None:
        self.offset_hist.add(t, (yaw_deg, pitch_deg))

    def pause(self, reason: str) -> None:
        self.paused_reason = reason
        self.active = False

    def resume(self, present_yaw: float, present_pitch: float) -> None:
        """Start again from where the head really is, so there is no jump."""
        if self.paused_reason:
            self.yaw = self.goal_yaw = present_yaw
            self.pitch = self.goal_pitch = present_pitch
            self.paused_reason = ""

    @property
    def state(self) -> str:
        if self.paused_reason:
            return "paused"
        if not self.active:
            return "idle"
        return "returning" if self.returning else "tracking"

    # -- a detection arrives
    def on_detection(self, t_img: float, box, now: float) -> bool:
        if self.paused_reason or box is None:
            return False
        p = self.p
        rate = self.gyro_hist.max_between(t_img - p["imu_window_s"], t_img + p["imu_window_s"])
        if rate is not None and rate > p["max_head_rate_dps"]:
            self.skipped_motion += 1
            return False
        base = self.cmd_hist.nearest(t_img - p["servo_lag_s"], 0.3) or (self.yaw, self.pitch)
        base_yaw, base_pitch = base
        off_yaw, off_pitch = self.offset_hist.between(t_img - p["servo_lag_s"], 0.3) or (0.0, 0.0)
        if p["use_imu_pitch"]:
            measured = self.tilt_hist.nearest(t_img, p["imu_max_gap_s"])
            if measured is not None:
                off_pitch = measured - base_pitch
        x, y, w, h, _conf = box
        u, v = aim_point(x, y, w, h, p["head_fraction"])
        ey, ep = pixel_to_angles(u, v, p["image_width"], p["image_height"], p["hfov_deg"],
                                 p["vfov_deg"], p["flip_x"], p["flip_y"])
        # Where the person is, seen from the commanded pose: the angle in the image plus the offset.
        ey, ep = ey + off_yaw, ep + off_pitch
        if abs(ey) > p["deadband_deg"]:
            self.goal_yaw = clamp(base_yaw + p["gain"] * ey, -p["yaw_limit_deg"], p["yaw_limit_deg"])
        if abs(ep) > p["deadband_deg"]:
            self.goal_pitch = clamp(base_pitch + p["gain"] * ep, -p["pitch_up_limit_deg"],
                                    p["pitch_down_limit_deg"])
        self.last_seen = now
        self.active = True
        self.used += 1
        return True

    # -- the control loop tick
    def tick(self, now: float, dt: float) -> Optional[Tuple[float, float]]:
        """Returns (yaw, pitch) to send now, or None to send nothing (the head is left alone)."""
        if self.paused_reason or not self.active:
            return None
        p = self.p
        speed = p["max_speed_dps"]
        self.returning = now - self.last_seen > p["lost_timeout_s"]
        if self.returning:
            self.goal_yaw = self.goal_pitch = 0.0
            speed = p["return_speed_dps"]
        self.yaw = step_towards(self.yaw, self.goal_yaw, speed * dt)
        self.pitch = step_towards(self.pitch, self.goal_pitch, speed * dt)
        self.cmd_hist.add(now, (self.yaw, self.pitch))
        if self.returning and self.yaw == 0.0 and self.pitch == 0.0:
            self.active = False        # back at centre with nobody in view: stop sending
        return self.yaw, self.pitch


TRACKER_DEFAULTS = {
    "image_width": 480, "image_height": 272,
    "hfov_deg": 40.0, "vfov_deg": 24.0, "flip_x": False, "flip_y": False,
    "target_class": "person", "min_confidence": 0.5, "head_fraction": 0.18,
    "gain": 0.5, "deadband_deg": 1.5, "max_speed_dps": 60.0, "return_speed_dps": 15.0,
    "yaw_limit_deg": 35.0, "pitch_up_limit_deg": 20.0, "pitch_down_limit_deg": 15.0,
    "lost_timeout_s": 3.0, "rate_hz": 15.0,
    "servo_lag_s": 0.08, "max_head_rate_dps": 40.0, "imu_window_s": 0.03, "imu_max_gap_s": 0.02,
    "use_imu_pitch": False,
}
