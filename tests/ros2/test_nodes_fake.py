"""Runs the four nodes against fake ROS, a fake daemon and a fake brain (real HTTP on localhost)."""
import json
import math
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace as NS

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fake_ros  # noqa: E402

fake_ros.install()
ROS2 = os.path.join(HERE, "..", "..", "ros2")
sys.path.insert(0, os.path.join(ROS2, "reachy_ros"))

LOG = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        LOG.append(("GET", self.path, self.headers.get("Authorization"), self.headers.get("Origin")))
        if self.path.startswith("/api/state/full"):
            self._send({"control_mode": "enabled",
                        "head_pose": {"x": 0, "y": 0, "z": 0, "roll": 0.0, "pitch": math.radians(5), "yaw": math.radians(-10)},
                        "target_head_pose": {"x": 0, "y": 0, "z": 0, "roll": 0.0, "pitch": 0.0, "yaw": math.radians(-15)},
                        "body_yaw": 0.1, "antennas_position": [0.2, -0.2]})
        elif self.path == "/api/move/running":
            self._send([])
        elif self.path == "/status":
            ok = self.headers.get("Authorization") == "Bearer testtoken"
            self._send({"t": "status", "brain": "offline", "talking": True, "estop": False, "error": ""}
                       if ok else {"error": "wrong or missing token"}, 200 if ok else 401)
        else:
            self._send({"detail": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        LOG.append(("POST", self.path, body, self.headers.get("Authorization")))
        if self.path == "/api/move/set_target":
            self._send({"status": "ok"})
        elif self.path == "/api/motors/set_mode/disabled":
            self._send({"status": "ok"})
        elif self.path.startswith("/action"):
            self._send({"ok": True, "message": "All servos are limp."})
        else:
            self._send({"detail": "not found"}, 404)


def test_all_nodes(tmp_path):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = tmp_path / "brain.env"
    env.write_text("GROQ_API_KEY=secret\nPHONE_TOKEN=testtoken\n")

    params = yaml.safe_load(open(os.path.join(ROS2, "config", "reachy_ros.yaml")))
    for name, d in params.items():
        fake_ros.PARAMS[name] = dict(d["ros__parameters"])
    url = f"http://127.0.0.1:{port}"
    for n in ("reachy_bridge", "brain_bridge"):
        fake_ros.PARAMS[n].update(brain_url=url, brain_env=str(env))
    fake_ros.PARAMS["reachy_bridge"]["daemon_url"] = url
    fake_ros.PARAMS["person_tracker"].update(image_width=480, image_height=272)

    import reachy_bridge, brain_bridge, person_tracker  # noqa: E401

    # --- bridge: state -> topics, target -> set_target, e-stop service
    b = reachy_bridge.ReachyBridge()
    time.sleep(0.4)
    js = b.pubs["/reachy/joint_states"].sent[-1]
    pos = dict(zip(js.name, js.position))
    assert abs(math.degrees(pos["head_yaw"]) + 10) < 1e-6 and pos["antenna_right"] == 0.2
    off = b.pubs["/reachy/head_offset"].sent[-1].vector          # what the brain adds to the head target
    assert abs(math.degrees(off.z) - 5) < 1e-6 and abs(math.degrees(off.y) - 5) < 1e-6
    assert b.pubs["/reachy/control_mode"].sent[-1].data == "enabled"
    assert b.pubs["/reachy/move_running"].sent[-1].data is False
    tm = fake_ros.Vector3Stamped(); tm.vector.y, tm.vector.z = math.radians(-6), math.radians(15)
    b.subs["/reachy/head_target"][0](tm)
    time.sleep(0.3)
    posts = [e for e in LOG if e[0] == "POST" and e[1] == "/api/move/set_target"]
    assert posts, "no set_target sent"
    hp = posts[-1][2]["target_head_pose"]
    assert abs(hp["yaw"] - math.radians(15)) < 1e-9 and abs(hp["pitch"] - math.radians(-6)) < 1e-9
    assert all(e[3] is None for e in LOG if e[0] == "GET")          # no Origin header ever sent
    resp = b.srvs["/reachy/emergency_stop"](None, NS(success=None, message=""))
    assert resp.success and "brain e-stop set" in resp.message
    act = [e for e in LOG if e[0] == "POST" and e[1].startswith("/action")][-1]
    assert act[1] == "/action?name=emergency_stop" and act[3] == "Bearer testtoken"

    # --- brain bridge: token used, status published, token never published
    bb = brain_bridge.BrainBridge()
    time.sleep(0.3)
    st = json.loads(bb.pubs["/reachy/brain_status"].sent[-1].data)
    assert st["online"] and st["talking"] is True and "testtoken" not in json.dumps(st)
    assert bb.pubs["/reachy/talking"].sent[-1].data is True

    # --- tracker: detections -> head targets, pauses on motors off
    t = person_tracker.PersonTracker()
    sub = lambda topic: t.subs[topic][0]
    sub("/reachy/control_mode")(fake_ros.String("enabled"))
    sub("/reachy/move_running")(fake_ros.Bool(False))
    sub("/reachy/estop")(fake_ros.Bool(False))
    jsmsg = fake_ros.JointState(); jsmsg.name = ["head_yaw", "head_pitch"]; jsmsg.position = [0.0, 0.0]
    sub("/reachy/joint_states")(jsmsg)
    tick = [cb for period, cb in t.timers if abs(period - 1 / 15) < 1e-9][0]
    tick()                                                            # resumes from the present pose
    det = fake_ros.PerceptionTargets()
    now = time.time(); det.header.stamp = NS(sec=int(now), nanosec=int((now % 1) * 1e9))
    rect = NS(x_offset=380, y_offset=40, width=60, height=150)
    det.targets = [NS(type="person", rois=[NS(type="person", confidence=0.9, rect=rect)])]
    sub("/hobot_dnn_detection")(det)
    for _ in range(10):
        tick()
    out = t.pubs["/reachy/head_target"].sent
    assert out and out[-1].vector.z < 0                               # person on the right: turn right
    status_cb = [cb for period, cb in t.timers if period == 0.5][0]
    status_cb()
    st = json.loads(t.pubs["/reachy/tracking_status"].sent[-1].data)
    assert st["state"] == "tracking" and st["frames_used"] == 1
    n = len(out)
    sub("/reachy/control_mode")(fake_ros.String("disabled"))
    tick(); tick()
    assert len(t.pubs["/reachy/head_target"].sent) == n                # nothing sent while limp
    status_cb()
    assert json.loads(t.pubs["/reachy/tracking_status"].sent[-1].data)["state"] == "paused"
    b.destroy_node(); bb.destroy_node(); srv.shutdown()


def test_imu_maths_with_fake_sensor(monkeypatch):
    import struct
    import imu_node
    reads = []

    class FakeDev:
        def __init__(self, bus, addr): pass
        def write(self, reg, val): pass
        def read(self, reg, n):
            if reg == 0x75:
                return bytes([0x74])
            # head pitched down 10 deg: accel x = -sin(10) g, z = cos(10) g; still
            ax = int(-math.sin(math.radians(10)) * 16384); az = int(math.cos(math.radians(10)) * 16384)
            reads.append(1)
            return struct.pack(">7h", ax, 0, az, 0, 0, 0, 0)
        def close(self): pass

    monkeypatch.setattr(imu_node, "I2CDevice", FakeDev)
    fake_ros.PARAMS["imu_node"] = {"zero_seconds": 0.2, "rate_hz": 100.0}
    node = imu_node.ImuNode()
    time.sleep(0.5)
    node._stop.set()
    imu = node.pubs["/reachy/imu"].sent[-1]
    assert abs(imu.linear_acceleration.z - 9.80665 * math.cos(math.radians(10))) < 0.01
    tilt = node.pubs["/reachy/head_tilt"].sent[-1]
    assert abs(tilt.vector.y) < math.radians(0.5)                   # zeroed at the start pose
    assert imu_node.parse_axis_map("-y,x,z") == [(-1.0, 1), (1.0, 0), (1.0, 2)]
