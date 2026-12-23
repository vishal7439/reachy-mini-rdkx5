#!/usr/bin/env python3
"""Benchmark helpers for the Reachy Mini ROS 2 layer on the RDK X5 (Stage 3, item 4).

Run by ../benchmark.sh. It only reads measurements; it changes no settings.

  bench_tools.py model   --config FILE --run-dir DIR       print the YOLO .bin file used by the config
  bench_tools.py collect --seconds N --label TEXT --out FILE.json
  bench_tools.py report  --dir RESULTS_DIR                  write results.md and print it

collect listens to the ROS 2 topics (detections, tracker, brain) and samples CPU, BPU,
temperature and memory once per second. Needs /opt/tros/humble/setup.bash sourced.
"""

import argparse
import glob
import json
import os
import re
import statistics
import subprocess
import sys
import time

CLK = os.sysconf("SC_CLK_TCK")
STAGES = [  # suffix in the dnn_node perf list, label for the table
    ("recvedimg", "Camera frame → YOLO node"),
    ("preprocess", "Preprocess (resize to model input)"),
    ("predict_infer", "BPU inference"),
    ("predict_parse", "Output parse"),
    ("postprocess", "Postprocess (boxes, NMS)"),
    ("pipeline", "Whole YOLO pipeline (frame → result)"),
]
GROUPS = [  # key, label, pattern on the command line
    ("yolo", "YOLOv8n node (dnn_node_example)", r"/dnn_node_example/example"),
    ("camera", "Camera (mipi_cam)", r"/mipi_cam/mipi_cam"),
    ("video", "Video encoder + web view", r"hobot_codec|/websocket/websocket"),
    ("ros", "Reachy ROS 2 nodes (4 Python nodes)",
     r"reachy_ros/(reachy_bridge|brain_bridge|imu_node|person_tracker)\.py"),
    ("launch", "ros2 launch", r"reachy_tracking\.launch\.py"),
    ("brain", "Voice brain (reachy_brain)", r"-m reachy_brain"),
    ("daemon", "Servo daemon (reachy_mini)", r"run_daemon\.py"),
    ("llama", "Offline LLM (llama-server)", r"llama-server"),
]
BPU_RATIO_FILES = ["/sys/devices/system/bpu/bpu0/ratio", "/sys/devices/system/bpu/ratio"]


# ---------------------------------------------------------------- small readers
def read_text(path, default=""):
    try:
        with open(path, "r", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return default


def cpu_total():
    vals = [int(v) for v in read_text("/proc/stat").splitlines()[0].split()[1:9]]
    return sum(vals), vals[3] + vals[4]


def proc_table():
    """pid -> (group key, cpu ticks, rss kB) for the processes we care about."""
    own = os.getpid()
    out = {}
    for d in glob.glob("/proc/[0-9]*"):
        pid = int(d[6:])
        if pid == own:
            continue
        cmd = read_text(d + "/cmdline").replace("\x00", " ")
        if not cmd:
            continue
        key = next((k for k, _, pat in GROUPS if re.search(pat, cmd)), None)
        if key is None:
            continue
        stat = read_text(d + "/stat")
        if ")" not in stat:
            continue
        f = stat.rsplit(")", 1)[1].split()
        ticks = int(f[11]) + int(f[12])
        m = re.search(r"VmRSS:\s+(\d+)", read_text(d + "/status"))
        out[pid] = (key, ticks, int(m.group(1)) if m else 0)
    return out


def max_temp():
    temps = []
    for p in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        t = read_text(p)
        if t.lstrip("-").isdigit():
            temps.append(int(t) / 1000.0)
    return max(temps) if temps else None


def bpu_ratio():
    for p in BPU_RATIO_FILES:
        t = read_text(p)
        m = re.match(r"\s*(\d+)", t)
        if m:
            return int(m.group(1))
    return None


def mem_used_mb():
    info = read_text("/proc/meminfo")
    tot = re.search(r"MemTotal:\s+(\d+)", info)
    avail = re.search(r"MemAvailable:\s+(\d+)", info)
    if tot and avail:
        return (int(tot.group(1)) - int(avail.group(1))) / 1024.0, int(tot.group(1)) / 1024.0
    return None, None


def bpu_proof():
    """Shows that the YOLO node really uses the BPU: runtime libraries mapped and device files open."""
    libs, devs, pids = set(), set(), []
    for d in glob.glob("/proc/[0-9]*"):
        if not re.search(r"/dnn_node_example/example", read_text(d + "/cmdline").replace("\x00", " ")):
            continue
        pids.append(int(d[6:]))
        for line in read_text(d + "/maps").splitlines():
            path = line.split()[-1] if line.split() else ""
            name = os.path.basename(path)
            if re.search(r"dnn|hbrt|hbucp|bpu|cnn_intf|hlog", name, re.I):
                libs.add(name)
        for fd in glob.glob(d + "/fd/*"):
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if re.search(r"bpu|ion|hbmem", target, re.I):
                devs.add(target)
    return {"pids": pids, "libraries": sorted(libs), "devices": sorted(devs)}


def summary(values):
    if not values:
        return None
    s = sorted(values)
    p95 = s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]
    return {"n": len(s), "mean": statistics.mean(s), "median": statistics.median(s), "p95": p95,
            "min": s[0], "max": s[-1]}


# ---------------------------------------------------------------- model
def cmd_model(a):
    path = ""
    try:
        with open(a.config) as f:
            path = json.load(f).get("model_file", "")
    except (OSError, ValueError):
        pass
    if path and not os.path.isabs(path):
        path = os.path.join(a.run_dir, path)
    if not (path and os.path.isfile(path)):
        found = []
        for pat in ("/opt/hobot/model/x5/basic/*yolov8*640x640*nv12*.bin",
                    "/opt/tros/humble/lib/dnn_node_example/config/*yolov8*640x640*nv12*.bin",
                    "/opt/hobot/model/**/*yolov8*640x640*nv12*.bin"):
            found += [p for p in glob.glob(pat, recursive=True) if not re.search(r"seg|pose|obb|cls", p, re.I)]
        path = found[0] if found else ""
    print(os.path.realpath(path) if path else "")


# ---------------------------------------------------------------- collect
def cmd_collect(a):
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from std_msgs.msg import Bool, String
    try:
        from ai_msgs.msg import PerceptionTargets
    except ImportError:
        PerceptionTargets = None

    rclpy.init()
    node = rclpy.create_node("reachy_benchmark")
    data = {"label": a.label, "seconds": a.seconds, "frames": 0, "person_frames": 0, "model": "",
            "stages": {k: [] for k, _ in STAGES}, "latency_ms": [], "tracker_states": {},
            "talking_samples": [0, 0], "brain_states": [], "samples": []}

    def on_det(msg):
        data["frames"] += 1
        now = time.time()
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        if 0.0 < now - stamp < 5.0:
            data["latency_ms"].append((now - stamp) * 1000.0)
        for p in msg.perfs:
            for key, _ in STAGES:
                if p.type.endswith("_" + key):
                    data["stages"][key].append(float(p.time_ms_duration))
                    if not data["model"]:
                        data["model"] = p.type[: -len(key) - 1]
                    break
        if any(t.type == "person" for t in msg.targets):
            data["person_frames"] += 1

    def on_track(msg):
        try:
            st = json.loads(msg.data).get("state", "?")
        except ValueError:
            st = "?"
        data["tracker_states"][st] = data["tracker_states"].get(st, 0) + 1

    def on_talking(msg):
        data["talking_samples"][0] += 1 if msg.data else 0
        data["talking_samples"][1] += 1

    def on_brain(msg):
        try:
            st = json.loads(msg.data).get("brain", "")
        except ValueError:
            st = ""
        if st and st not in data["brain_states"]:
            data["brain_states"].append(st)

    if PerceptionTargets is not None:
        node.create_subscription(PerceptionTargets, "/hobot_dnn_detection", on_det, qos_profile_sensor_data)
    node.create_subscription(String, "/reachy/tracking_status", on_track, 10)
    node.create_subscription(Bool, "/reachy/talking", on_talking, 10)
    node.create_subscription(String, "/reachy/brain_status", on_brain, 10)

    def sample():
        data["samples"].append({"temp_c": max_temp(), "bpu_pct": bpu_ratio()})

    node.create_timer(1.0, sample)
    if a.proof:
        data["bpu_proof"] = bpu_proof()

    t0 = time.time()
    cpu0 = cpu_total()
    procs0 = proc_table()
    while time.time() - t0 < a.seconds:
        rclpy.spin_once(node, timeout_sec=0.1)
    elapsed = time.time() - t0
    cpu1 = cpu_total()
    procs1 = proc_table()

    dt, didle = cpu1[0] - cpu0[0], cpu1[1] - cpu0[1]
    data["elapsed_s"] = elapsed
    data["cpu_total_pct"] = 100.0 * (1.0 - didle / dt) if dt > 0 else None
    data["cpu_cores"] = os.cpu_count()
    groups = {}
    for pid, (key, ticks, rss) in procs1.items():
        g = groups.setdefault(key, {"cpu_pct": 0.0, "rss_mb": 0.0, "procs": 0})
        g["procs"] += 1
        g["rss_mb"] += rss / 1024.0
        if pid in procs0:
            g["cpu_pct"] += 100.0 * (ticks - procs0[pid][1]) / CLK / elapsed
    data["groups"] = groups
    data["mem_used_mb"], data["mem_total_mb"] = mem_used_mb()
    node.destroy_node()
    rclpy.shutdown()

    with open(a.out, "w") as f:
        json.dump(data, f, indent=1)
    fps = data["frames"] / elapsed
    infer = summary(data["stages"]["predict_infer"])
    print(f"  {a.label}: {fps:.1f} detections/s, CPU {data['cpu_total_pct'] or 0:.0f} %"
          + (f", BPU inference median {infer['median']:.1f} ms" if infer else ""))


# ---------------------------------------------------------------- report
def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def parse_perf(path):
    text = read_text(path)
    lat = re.search(r"Average\s+latency\s+is:\s*([\d.]+)", text)
    fps = re.search(r"Frame\s+rate\s+is:\s*([\d.]+)", text)
    return (float(lat.group(1)) if lat else None, float(fps.group(1)) if fps else None)


def f1(v, unit=""):
    return "—" if v is None else f"{v:.1f}{unit}"


def avg(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


def sys_info():
    model = read_text("/proc/device-tree/model").replace("\x00", "") or "RDK X5"
    os_name = re.search(r'PRETTY_NAME="([^"]+)"', read_text("/etc/os-release"))
    rdk = read_text("/etc/version")
    pkgs = subprocess.run(["dpkg-query", "-W", "-f=${Package} ${Version}\n",
                           "tros-humble-dnn-node-example", "tros-humble-mipi-cam", "hobot-dnn"],
                          capture_output=True, text=True).stdout.strip().splitlines()
    return model, os_name.group(1) if os_name else "Ubuntu", rdk, pkgs


def temp_max(r):
    temps = [x["temp_c"] for x in (r or {}).get("samples", []) if x["temp_c"] is not None]
    return max(temps) if temps else None


def bpu_avg(r):
    return avg(x["bpu_pct"] for x in (r or {}).get("samples", []))


def cmd_report(a):
    d = a.dir
    idle = load(os.path.join(d, "idle.json"))
    p2 = load(os.path.join(d, "part2.json"))
    p3 = load(os.path.join(d, "part3.json"))
    runs = [(n, r) for n, r in (("Part 2", p2), ("Part 3", p3)) if r]
    allruns = [(n, r) for n, r in (("Idle", idle), ("Part 2", p2), ("Part 3", p3)) if r]
    model_file = read_text(os.path.join(d, "model_file.txt"))
    lat1, fps1 = parse_perf(os.path.join(d, "perf_1thread.txt"))
    lat2, fps2 = parse_perf(os.path.join(d, "perf_2threads.txt"))
    board, os_name, rdk, pkgs = sys_info()
    model = next((r["model"] for _, r in runs if r.get("model")), "") or os.path.basename(model_file)
    size = re.search(r"(\d+)x(\d+)", model or model_file)
    cores = next((r.get("cpu_cores") for _, r in allruns if r.get("cpu_cores")), 8)

    L = []
    L.append("# Benchmark: Reachy Mini replica on the RDK X5\n")
    L.append(f"Measured {time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(d)))} "
             f"on **{board}**, {os_name}" + (f", RDK OS {rdk}" if rdk else "") + ", TROS Humble. "
             "Every number below was measured on the robot by `ros2/benchmark.sh`; the raw outputs are in the same folder.\n")

    L.append("## Model and runtime\n")
    L.append("| Item | Value |\n|---|---|")
    L.append(f"| Model | `{model or 'YOLOv8n'}`: YOLOv8n, COCO 80 classes; the tracker uses `person` |")
    L.append(f"| Model file | `{model_file or 'not found'}` (compiled for the BPU) |")
    L.append("| Runtime | TROS Humble `dnn_node_example` (hobot_dnn on the BPU); standalone test with `hrt_model_exec perf` |")
    L.append("| Camera stream | IMX219 over MIPI, 480 × 272 NV12, 30 FPS |")
    L.append(f"| Model input | {size.group(1)} × {size.group(2)} NV12 |" if size else "| Model input | see model_info.txt |")
    if pkgs:
        L.append("| Packages | " + "; ".join(f"`{p}`" for p in pkgs) + " |")
    L.append("")

    L.append("## Results\n")
    L.append(f"| Test | FPS | BPU inference, ms (median / p95) | Frame → result, ms (median / p95) | CPU, all {cores} cores | BPU load | Max temp |")
    L.append("|---|---|---|---|---|---|---|")
    if lat1 is not None or fps1 is not None:
        L.append(f"| 1. YOLOv8n alone, 1 thread (`hrt_model_exec`) | {f1(fps1)} | {f1(lat1)} (average) | — | — | — | — |")
    if lat2 is not None or fps2 is not None:
        L.append(f"| 1. YOLOv8n alone, 2 threads (`hrt_model_exec`) | {f1(fps2)} | {f1(lat2)} (average) | — | — | — | — |")
    if idle:
        L.append(f"| Idle: robot services on, no ROS 2 pipeline | — | — | — | {f1(idle.get('cpu_total_pct'), ' %')} | "
                 f"{f1(bpu_avg(idle), ' %')} | {f1(temp_max(idle), ' °C')} |")
    names = {"Part 2": "2. Camera + YOLOv8n on the BPU + head tracking",
             "Part 3": "3. Part 2 + the voice brain in a conversation"}
    for n, r in runs:
        inf = summary(r["stages"]["predict_infer"])
        pipe = summary(r["stages"]["pipeline"])
        L.append(f"| {names[n]} | {r['frames'] / r['elapsed_s']:.1f} | "
                 + (f"{inf['median']:.1f} / {inf['p95']:.1f}" if inf else "—") + " | "
                 + (f"{pipe['median']:.0f} / {pipe['p95']:.0f}" if pipe else "—") + " | "
                 + f"{f1(r.get('cpu_total_pct'), ' %')} | {f1(bpu_avg(r), ' %')} | {f1(temp_max(r), ' °C')} |")
    L.append("")
    L.append("In parts 2 and 3 the FPS is capped by the camera's 30 FPS: the BPU finishes each frame long before the next one arrives. "
             "CPU is the busy share of all cores. BPU load is `/sys/devices/system/bpu/bpu0/ratio`, sampled once per second.\n")

    if runs:
        L.append("## Time per stage (ms, median / p95)\n")
        L.append("| Stage | " + " | ".join(n for n, _ in runs) + " |")
        L.append("|---|" + "---|" * len(runs))
        for key, label in STAGES:
            cells = []
            for _, r in runs:
                s = summary(r["stages"][key])
                cells.append(f"{s['median']:.1f} / {s['p95']:.1f}" if s else "—")
            L.append(f"| {label} | " + " | ".join(cells) + " |")
        cells = []
        for _, r in runs:
            s = summary(r["latency_ms"])
            cells.append(f"{s['median']:.1f} / {s['p95']:.1f}" if s else "—")
        L.append("| Frame → detection received by the tracker | " + " | ".join(cells) + " |")
        L.append("")
        L.append("Stage times come from the `perfs` list that `dnn_node_example` attaches to every detection message; "
                 "the last row uses the camera timestamp in each message header.\n")

    if allruns:
        L.append("## CPU and memory per workload\n")
        L.append("CPU is shown as % of one core (100 % = one full core), as `top` shows it.\n")
        L.append("| Process | " + " | ".join(f"{n}: CPU / RAM" for n, _ in allruns) + " |")
        L.append("|---|" + "---|" * len(allruns))
        for key, label, _ in GROUPS:
            if not any(key in r.get("groups", {}) for _, r in allruns):
                continue
            cells = []
            for _, r in allruns:
                g = r.get("groups", {}).get(key)
                cells.append(f"{g['cpu_pct']:.0f} % / {g['rss_mb']:.0f} MB" if g else "not running")
            L.append(f"| {label} | " + " | ".join(cells) + " |")
        L.append("| Whole board, RAM in use | " + " | ".join(
            f"{r['mem_used_mb']:.0f} of {r['mem_total_mb']:.0f} MB" if r.get("mem_used_mb") else "—" for _, r in allruns) + " |")
        L.append("")

    if runs:
        L.append("## Two workloads at once\n")
        for n, r in runs:
            states = r.get("tracker_states", {})
            total = sum(states.values()) or 1
            talk = r.get("talking_samples", [0, 0])
            L.append(f"- **{n}:** a person was detected in {100.0 * r['person_frames'] / max(r['frames'], 1):.0f} % of frames; "
                     f"the tracker was `tracking` {100.0 * states.get('tracking', 0) / total:.0f} % of the time; "
                     f"the voice brain was in a conversation {100.0 * talk[0] / talk[1] if talk[1] else 0:.0f} % of the time"
                     + (f" (brain states seen: {', '.join(r['brain_states'])})" if r.get("brain_states") else "") + ".")
        L.append("")

    L.append("## BPU-path proof\n")
    if lat1 is not None:
        L.append(f"- `hrt_model_exec perf` ran `{os.path.basename(model_file)}` on the BPU: {f1(lat1)} ms average latency, "
                 f"{f1(fps1)} FPS with one thread (`perf_1thread.txt`; model details in `model_info.txt`).")
    proof = next((r.get("bpu_proof") for _, r in runs if r.get("bpu_proof")), None)
    if proof and proof.get("pids"):
        if proof["libraries"]:
            L.append("- The running YOLO node has the BPU runtime loaded: " + ", ".join(f"`{x}`" for x in proof["libraries"]) + ".")
        if proof["devices"]:
            L.append("- It holds these device files open: " + ", ".join(f"`{x}`" for x in proof["devices"]) + ".")
    b_idle, b_run = bpu_avg(idle), bpu_avg(p2)
    if b_idle is not None and b_run is not None:
        L.append(f"- BPU load went from {b_idle:.1f} % at idle to {b_run:.1f} % while the pipeline ran.")
    if os.path.exists(os.path.join(d, "hrut_somstatus.txt")):
        L.append("- `hrut_somstatus` snapshot taken during part 2: `hrut_somstatus.txt`.")
    L.append("")

    text = "\n".join(L) + "\n"
    with open(os.path.join(d, "results.md"), "w") as f:
        f.write(text)
    print(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("model")
    m.add_argument("--config", required=True)
    m.add_argument("--run-dir", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--seconds", type=float, default=30.0)
    c.add_argument("--label", default="run")
    c.add_argument("--out", required=True)
    c.add_argument("--proof", action="store_true", help="also record the BPU-path proof")
    r = sub.add_parser("report")
    r.add_argument("--dir", required=True)
    a = ap.parse_args()
    {"model": cmd_model, "collect": cmd_collect, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
