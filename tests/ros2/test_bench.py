"""Runs bench_tools collect (with fake ROS messages) and report on this computer."""
import json
import os
import sys
import time
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(__file__))
import fake_ros
fake_ros.install()
from fake_ros import Node, PerceptionTargets, String, Bool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "ros2", "tools"))
import bench_tools as bt

state = {}
def create_node(name):
    n = Node(name); state["node"] = n; state["t_timer"] = 0.0; return n
def spin_once(node, timeout_sec=0.1):
    time.sleep(0.03)
    now = time.time()
    m = PerceptionTargets()
    m.header.stamp = NS(sec=int(now - 0.05), nanosec=int(((now - 0.05) % 1) * 1e9))
    m.perfs = [NS(type="yolov8n_640x640_nv12_" + k, time_ms_duration=v) for k, v in
               (("recvedimg", 36.0), ("preprocess", 3.0), ("predict_infer", 7.0), ("predict_parse", 0.0),
                ("postprocess", 4.0), ("pipeline", 51.0))]
    m.targets = [NS(type="person")]
    for cb in node.subs.get("/hobot_dnn_detection", []): cb(m)
    for cb in node.subs.get("/reachy/tracking_status", []): cb(String(json.dumps({"state": "tracking"})))
    for cb in node.subs.get("/reachy/talking", []): cb(Bool(True))
    for cb in node.subs.get("/reachy/brain_status", []): cb(String(json.dumps({"brain": "listening"})))
    if now - state["t_timer"] > 1.0:
        state["t_timer"] = now
        for _, cb in node.timers: cb()


def test_collect_and_report(tmp_path, monkeypatch):
    import rclpy                                          # the stand-in that is installed now
    monkeypatch.setattr(rclpy, "create_node", create_node, raising=False)
    monkeypatch.setattr(rclpy, "spin_once", spin_once, raising=False)
    d = str(tmp_path)
    for label, fn, proof in (("Idle", "idle.json", False), ("Part 2", "part2.json", True), ("Part 3", "part3.json", False)):
        bt.cmd_collect(NS(seconds=2.0, label=label, out=os.path.join(d, fn), proof=proof))
    open(os.path.join(d, "model_file.txt"), "w").write("/opt/hobot/model/x5/basic/yolov8_640x640_nv12.bin\n")
    open(os.path.join(d, "perf_1thread.txt"), "w").write(
        "Running condition:\n  Thread number is: 1\n  Frame count   is: 200\nPerf result:\n"
        "  Frame totally latency is: 1418.5 ms\n  Average    latency    is: 7.092740 ms\n  Frame      rate       is: 138.856383 FPS\n")
    open(os.path.join(d, "perf_2threads.txt"), "w").write(
        "Perf result:\n  Average    latency    is: 12.4 ms\n  Frame      rate       is: 160.2 FPS\n")
    bt.cmd_report(NS(dir=d))
    r = json.load(open(os.path.join(d, "part2.json")))
    assert r["frames"] > 20 and r["model"] == "yolov8n_640x640_nv12", r["model"]
    assert abs(bt.summary(r["stages"]["predict_infer"])["median"] - 7.0) < 1e-9
    assert 30 < bt.summary(r["latency_ms"])["median"] < 2000
    assert bt.parse_perf(os.path.join(d, "perf_1thread.txt")) == (7.09274, 138.856383)
    text = open(os.path.join(d, "results.md")).read()
    for must in ("| Model | `yolov8n_640x640_nv12`", "138.9", "BPU-path proof", "Time per stage", "| BPU inference | 7.0 / 7.0"):
        assert must in text, must
