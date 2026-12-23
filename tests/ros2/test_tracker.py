"""Tests for the ROS-free tracking maths (run: python3 -m pytest tests/ros2)."""
import math
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "ros2", "reachy_ros"))
from common import (TRACKER_DEFAULTS, History, TrackerCore, aim_point, best_person,  # noqa: E402
                    pixel_to_angles, rpy_to_quaternion, step_towards)


def test_signs():
    W, H = 480, 272
    yaw, pitch = pixel_to_angles(W, H / 2, W, H, 40, 24)          # right edge
    assert yaw < 0 and abs(yaw + 20) < 1e-6 and abs(pitch) < 1e-9
    yaw, pitch = pixel_to_angles(0, H / 2, W, H, 40, 24)          # left edge
    assert abs(yaw - 20) < 1e-6
    _, pitch = pixel_to_angles(W / 2, H, W, H, 40, 24)            # bottom: look down
    assert abs(pitch - 12) < 1e-6
    yaw, _ = pixel_to_angles(W, H / 2, W, H, 40, 24, flip_x=True)
    assert yaw > 0


def test_aim_and_step():
    assert aim_point(100, 50, 40, 100, 0.2) == (120, 70)
    assert step_towards(0, 10, 3) == 3 and step_towards(9, 10, 3) == 10 and step_towards(0, -10, 3) == -3


def test_history():
    h = History(1.0)
    for i in range(20):
        h.add(i * 0.1, i)
    assert len(h.t) <= 11                     # only the last second kept
    assert h.nearest(1.52, 0.05) == 15
    assert h.nearest(5.0, 0.05) is None
    assert h.max_between(1.0, 1.3) == 13


def test_best_person():
    def roi(t, x, y, w, h, c):
        return NS(type=t, confidence=c, rect=NS(x_offset=x, y_offset=y, width=w, height=h))
    targets = [NS(type="person", rois=[roi("person", 0, 0, 10, 10, 0.9)]),
               NS(type="person", rois=[roi("person", 50, 50, 40, 80, 0.8)]),
               NS(type="cup", rois=[roi("cup", 0, 0, 200, 200, 0.99)]),
               NS(type="person", rois=[roi("person", 0, 0, 300, 300, 0.2)])]
    assert best_person(targets, "person", 0.5)[:4] == (50, 50, 40, 80)


def test_quaternion_yaw():
    x, y, z, w = rpy_to_quaternion(0, 0, math.radians(90))
    assert abs(z - math.sqrt(0.5)) < 1e-9 and abs(w - math.sqrt(0.5)) < 1e-9


def simulate(true_hfov, true_vfov, person_yaw=25.0, person_pitch=-8.0, seconds=6.0, moving_imu=False):
    """Camera on the head, person fixed in the world; the head follows the command with lag."""
    p = dict(TRACKER_DEFAULTS)
    core = TrackerCore(p)
    core.resume(0.0, 0.0)
    W, H = p["image_width"], p["image_height"]
    dt_tick, dt_cam = 1 / p["rate_hz"], 1 / 30.0
    head_yaw = head_pitch = 0.0
    t, next_cam, cmd = 0.0, 0.0, (0.0, 0.0)
    trace = []
    while t < seconds:
        # the servos follow the command with a first-order lag (~80 ms)
        head_yaw += (cmd[0] - head_yaw) * min(1.0, dt_tick / 0.08)
        head_pitch += (cmd[1] - head_pitch) * min(1.0, dt_tick / 0.08)
        core.add_gyro(t, 0.0 if not moving_imu else 100.0)
        if t >= next_cam:
            ey, ep = person_yaw - head_yaw, person_pitch - head_pitch     # where the person is
            if abs(ey) < true_hfov / 2 and abs(ep) < true_vfov / 2:
                u = W / 2 - math.tan(math.radians(ey)) / math.tan(math.radians(true_hfov / 2)) * W / 2
                v = H / 2 + math.tan(math.radians(ep)) / math.tan(math.radians(true_vfov / 2)) * H / 2
                box = (u - 20, v - 0.18 * 100, 40, 100, 0.9)
                core.on_detection(t - 0.063, box, t)                      # 63 ms detection delay
            next_cam += dt_cam
        out = core.tick(t, dt_tick)
        if out is not None:
            cmd = out
        trace.append((t, head_yaw, head_pitch))
        t += dt_tick
    return core, trace


def test_converges_with_right_fov():
    core, trace = simulate(40, 24, person_yaw=15.0, person_pitch=-6.0)
    t, y, pch = trace[-1]
    assert abs(y - 15) < 2.0 and abs(pch + 6) < 2.0
    peak = max(tr[1] for tr in trace)
    assert peak < 15 + 3                                   # no big overshoot


def test_converges_when_real_fov_is_wider():
    core, trace = simulate(62.2, 48.8)                    # full-sensor lens FOV instead of the guess
    t, y, pch = trace[-1]
    assert abs(y - 25) < 2.5 and abs(pch + 8) < 2.5
    assert max(tr[1] for tr in trace) < 25 + 4


def test_limits_hold():
    core, trace = simulate(62.2, 48.8, person_yaw=60.0, person_pitch=30.0, seconds=8)
    assert max(abs(tr[1]) for tr in trace) <= TRACKER_DEFAULTS["yaw_limit_deg"] + 0.01
    assert max(tr[2] for tr in trace) <= TRACKER_DEFAULTS["pitch_down_limit_deg"] + 0.01


def test_imu_gate_skips_frames_while_turning_fast():
    core, trace = simulate(40, 24, person_yaw=10.0, moving_imu=True, seconds=2)
    assert core.used <= 1 and core.skipped_motion > 10        # only the very first frame, before any IMU data
    assert abs(trace[-1][1]) <= 5.5                               # only that first frame moved the head


def test_returns_to_centre_and_goes_idle():
    p = dict(TRACKER_DEFAULTS)
    core = TrackerCore(p)
    core.resume(0, 0)
    core.on_detection(0.0, (400, 50, 40, 100, 0.9), 0.0)
    t = 0.0
    while t < 1.0:
        core.tick(t, 1 / 15); t += 1 / 15
    assert core.yaw < -5
    while t < 12.0:
        core.tick(t, 1 / 15); t += 1 / 15
    assert core.yaw == 0 and core.state == "idle" and core.tick(t, 1 / 15) is None


def test_pause_and_resume_without_jump():
    core = TrackerCore(dict(TRACKER_DEFAULTS))
    core.resume(0, 0)
    core.pause("motors off")
    assert core.on_detection(0, (0, 0, 10, 10, 0.9), 0) is False and core.tick(0, 0.1) is None
    core.resume(12.0, 20.0)                                # e.g. after Sleep, head is down
    assert core.yaw == 12.0 and core.pitch == 20.0 and core.state == "idle"


def follow(tell_offset):
    """12 s of tracking a person at +10 degrees while the brain sways the head (Pollen's speech sway:
    11 degrees, 0.6 times a second). Returns how far the commanded yaw wandered over the last 6 s."""
    core = TrackerCore(dict(TRACKER_DEFAULTS))
    core.resume(0.0, 0.0)
    sway = lambda t: 11.25 * math.sin(2 * math.pi * 0.6 * t)
    commands, waiting, wandered = [(0.0, 0.0)], [], []
    commanded = lambda t: next((c for at, c in reversed(commands) if at <= t), 0.0)
    for i in range(1200):                                     # 100 steps a second
        t = 1000.0 + i * 0.01
        if i % 10 == 0 and tell_offset:
            core.add_offset(t, sway(t), 0.0)                  # the bridge, 10 times a second
        if i % 3 == 0:                                        # the camera: servo lag 80 ms, result 51 ms later
            seen = 10.0 - (commanded(t - 0.08) + sway(t - 0.08))
            u = 240 - 240 * math.tan(math.radians(seen)) / math.tan(math.radians(20.0))
            waiting.append((t + 0.051, t, (u - 60, 136 - 0.18 * 200, 120, 200, 0.9)))
        while waiting and waiting[0][0] <= t:
            _, t_img, box = waiting.pop(0)
            core.on_detection(t_img, box, t)
        if i % 7 == 0:                                        # the tracker's loop, 15 times a second
            out = core.tick(t, 1 / 15)
            if out:
                commands.append((t, out[0]))
                if i > 600:
                    wandered.append(out[0])
    return max(wandered) - min(wandered), sum(wandered) / len(wandered)


def test_the_brains_own_head_movement_is_not_chased():
    without, _ = follow(tell_offset=False)
    with_offset, average = follow(tell_offset=True)
    assert without > 10                                       # it used to chase the sway
    assert with_offset < 4 and abs(average - 10.0) < 1.5      # now it stays on the person


def test_history_between():
    h = History(5.0)
    h.add(1.0, (0.0, 10.0))
    h.add(1.1, (10.0, 20.0))
    a, b = h.between(1.05, 0.3)
    assert abs(a - 5.0) < 1e-9 and abs(b - 15.0) < 1e-9
    assert h.between(1.2, 0.3) == (10.0, 20.0) and h.between(3.0, 0.3) is None
