"""One look at the whole robot: one line per part, and what to do about a problem.

    daemon/.venv/bin/python tools/robot_check.py              (or: ./robot.sh status)
    daemon/.venv/bin/python tools/robot_check.py --wait 90    waits until the robot is ready
    daemon/.venv/bin/python tools/robot_check.py --sleep      the robot goes to sleep, servos limp

It only reads (apart from --sleep), so nothing moves. The phone token is read from brain/brain.env
and sent only to the brain on this board; it is never printed.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
VISION_LOG = os.environ.get("REACHY_ROS_LOG", "/tmp/reachy_ros.log")
IMU_BUS, IMU_ADDRESS = 0, 0x68
OK, OFF, BAD = "OK", "--", "!!"
Line = Tuple[str, str, str]


def env_value(key: str, default: str = "") -> str:
    """One setting from brain.env, or the default when it is missing."""
    try:
        text = (ROOT / "brain" / "brain.env").read_text()
    except OSError:
        return default
    found = re.findall(rf"^[ \t]*(?:export[ \t]+)?{key}=(.*)$", text, re.M)
    return found[-1].strip().strip("'\"") if found else default


def ask(url: str, token: str = "", post: bool = False, timeout: float = 5.0) -> Tuple[Optional[Dict[str, Any]], str]:
    """(answer, "") or (None, why not)."""
    request = urllib.request.Request(url, method="POST" if post else "GET", data=b"" if post else None)
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode()), ""
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode())
            return None, str(body.get("error") or body.get("detail") or e)
        except (ValueError, AttributeError):
            return None, str(e)
    except (OSError, ValueError) as e:
        return None, str(getattr(e, "reason", e))


def daemon_url() -> str:
    return env_value("DAEMON_URL", "http://127.0.0.1:8100").rstrip("/")


def brain_url() -> str:
    return "http://127.0.0.1:" + (env_value("LISTEN_PORT") or "8765")


def daemon_status() -> Tuple[Optional[Dict[str, Any]], str]:
    return ask(daemon_url() + "/api/daemon/status")


def brain_status() -> Tuple[Optional[Dict[str, Any]], str]:
    return ask(brain_url() + "/status", token=env_value("PHONE_TOKEN"))


# ---------------------------------------------------------------------- the parts


def check_services() -> List[Line]:
    lines: List[Line] = []
    for service, name in (("reachy-daemon", "Servo service"), ("reachy-brain", "Brain service"),
                          ("llama-server", "Offline AI")):
        try:
            state = subprocess.run(["systemctl", "is-active", service], capture_output=True, text=True).stdout.strip()
        except OSError:
            state = "unknown (no systemctl here)"
        if state == "active":
            lines.append((OK, name, f"{service} is running"))
        elif service == "llama-server":
            lines.append((OFF, name, f"{service} is {state or 'not installed'}: no answers without internet"))
        else:
            lines.append((BAD, name, f"{service} is {state or 'not installed'}: sudo systemctl start {service}"))
    return lines


def check_daemon() -> Line:
    data, why = daemon_status()
    if data is None:
        return BAD, "Servo daemon", f"no answer at {daemon_url()} ({why})"
    state = str(data.get("state"))
    mode = str((data.get("backend_status") or {}).get("motor_control_mode", "unknown"))
    if state != "running":
        return BAD, "Servo daemon", f"{state}: {data.get('error') or 'no reason given'}"
    return OK, "Servo daemon", f"running, motors {mode}" + (" (limp)" if mode == "disabled" else "")


def servo_settings() -> Tuple[int, int]:
    """(bus, address) of the PCA9685 from config/servo_calibration.yaml."""
    text = (ROOT / "config" / "servo_calibration.yaml").read_text()
    bus = re.search(r"^bus:\s*(\d+)", text, re.M)
    address = re.search(r"^address:\s*(0x[0-9a-fA-F]+|\d+)", text, re.M)
    return int(bus.group(1)) if bus else 5, int(address.group(1), 0) if address else 0x40


def check_servo_board() -> Line:
    try:
        from smbus2 import SMBus
    except ImportError:
        return OFF, "Servo board", "not checked: run this with daemon/.venv/bin/python"
    try:
        bus, address = servo_settings()
        i2c = SMBus(bus)
        try:
            asleep = bool(i2c.read_byte_data(address, 0x00) & 0x10)
            with_signal = 0
            for channel in range(9):
                on_l, on_h, off_l, off_h = (i2c.read_byte_data(address, 6 + 4 * channel + i) for i in range(4))
                with_signal += not off_h & 0x10 and bool(on_l or on_h or off_l or off_h)
        finally:
            i2c.close()
    except (OSError, ValueError) as e:
        return BAD, "Servo board", f"PCA9685 is not answering ({e}): check its wires and the bus number in config/"
    signal = 0 if asleep else with_signal
    return OK, "Servo board", f"PCA9685 0x{address:02X} on I2C bus {bus}, {signal} of 9 servos get a signal"


def check_imu() -> Line:
    try:
        from smbus2 import SMBus
        i2c = SMBus(IMU_BUS)
        try:
            who = i2c.read_byte_data(IMU_ADDRESS, 0x75)
        finally:
            i2c.close()
    except ImportError:
        return OFF, "IMU", "not checked: run this with daemon/.venv/bin/python"
    except OSError as e:
        return BAD, "IMU", f"not answering on I2C bus {IMU_BUS} ({e}): check its wires (pins 27 and 28)"
    return OK, "IMU", f"0x{IMU_ADDRESS:02X} on I2C bus {IMU_BUS}, WHO_AM_I 0x{who:02X}"


def check_brain() -> List[Line]:
    data, why = brain_status()
    if data is None:
        return [(BAD, "Voice brain", f"no answer at {brain_url()} ({why})")]
    where = {"online": "Groq online", "offline": "offline on this board", "idle": "waiting for the phone"}
    text = (f"{data.get('version')}, mode {data.get('brain_mode')}, now {where.get(str(data.get('brain')), data.get('brain'))}, "
            f"voice {data.get('voice_style')}")
    lines: List[Line] = [(OK, "Voice brain", text)]
    if not env_value("GROQ_API_KEY") and data.get("brain_mode") != "offline":
        lines.append((BAD, "Groq key", "not set: bash brain/scripts/set_groq_key.sh"))
    if data.get("robot_error"):
        lines.append((BAD, "Robot", str(data["robot_error"])))
    if data.get("estop"):
        lines.append((BAD, "Emergency stop", "is on: press Wake up in the app when it is safe"))
    if data.get("asleep"):
        lines.append((OFF, "Sleep", "the robot sleeps: talk to it or press Wake up"))
    lines.append((OK, "Phone", "connected, conversation on") if data.get("talking")
                 else (OFF, "Phone", "no conversation now: open the app"))
    if not data.get("offline_ready"):
        lines.append((OFF, "Speech models", "still loading (about 20 s after a start), or missing"))
    return lines


def check_vision() -> Line:
    found = subprocess.run(["pgrep", "-f", "^[^ ]*/lib/dnn_node_example/"], capture_output=True, text=True).stdout.split()
    if not found:
        return OFF, "Vision", "not running (start it with: ./robot.sh start tracking)"
    try:
        with open(VISION_LOG, "rb") as f:
            f.seek(max(0, os.path.getsize(VISION_LOG) - 200_000))
            log = f.read().decode(errors="replace")
        fps = re.findall(r"Smart fps: ([\d.]+).*?infer time ms: ([\d.]+)", log)
    except OSError:
        fps = []
    speed = f" at {fps[-1][0]} FPS, {fps[-1][1]} ms per image on the BPU" if fps else ""
    return OK, "Vision", f"camera and YOLOv8 running{speed}"


def check_board() -> Line:
    temps = []
    for path in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        try:
            value = float(Path(path).read_text())
            temps.append(value / 1000 if value > 1000 else value)
        except (OSError, ValueError):
            pass
    memory = dict(re.findall(r"^(\w+):\s+(\d+) kB", Path("/proc/meminfo").read_text(), re.M))
    free = int(memory.get("MemAvailable", 0)) // 1024
    hot = max(temps, default=0.0)
    text = (f"{hot:.0f} C, " if temps else "") + f"{free} MB memory free, load {os.getloadavg()[0]:.1f}"
    if free < 150:
        text += ": very little. While you are online, sudo systemctl stop llama-server frees 1.8 GB"
    return (BAD if hot >= 85 or free < 150 else OK), "RDK X5", text


def report() -> int:
    print(f"Reachy Mini on RDK X5, {time.strftime('%Y-%m-%d %H:%M:%S')}")
    lines = check_services() + [check_daemon(), check_servo_board(), check_imu()] + check_brain()
    lines += [check_vision(), check_board()]
    for mark, name, text in lines:
        print(f"  {mark:<3} {name:<15} {text}")
    bad = sum(1 for mark, _, _ in lines if mark == BAD)
    print("Everything that is running is fine." if not bad else f"{bad} problem{'s' if bad > 1 else ''}: see the lines with !!")
    return 1 if bad else 0


# ---------------------------------------------------------------------- --wait and --sleep


def wait_ready(seconds: float) -> bool:
    """Until the servo daemon and the brain answer, the brain has found the daemon (it looks every two
    seconds) and the speech models are loaded. A daemon with an error is reported, not waited for."""
    end = time.monotonic() + seconds
    models_until = 0.0
    said = ""
    while time.monotonic() < end:
        daemon, _ = daemon_status()
        brain, _ = brain_status()
        state = str((daemon or {}).get("state", "off"))
        found = brain is not None and (state == "error" or (state == "running" and brain.get("robot") is not False))
        if found:
            models_until = models_until or time.monotonic() + 45.0
            if brain.get("offline_ready", True) or time.monotonic() > models_until:
                return True      # models that are missing are in the report
        now = f"servo daemon: {state}, brain: {'starting' if brain is None else 'loading the speech models' if found else 'ready'}"
        if now != said:
            print("  ...", now)
            said = now
        time.sleep(1.0)
    print(f"  Not ready after {seconds:.0f} s.")
    return False


def go_to_sleep() -> bool:
    """The brain's Sleep button, then wait until the servos are limp."""
    daemon, _ = daemon_status()
    if daemon is None or daemon.get("state") != "running":
        print("The servo daemon is not running, so there is nothing to put to sleep.")
        return False
    if (daemon.get("backend_status") or {}).get("motor_control_mode") != "enabled":
        print("The servos are already limp.")
        return True
    answer, why = ask(brain_url() + "/action?name=sleep", token=env_value("PHONE_TOKEN"), post=True, timeout=20)
    if answer is None or not answer.get("ok"):
        print(f"The brain could not do it ({why or (answer or {}).get('error')}): asking the servo daemon.")
        ask(daemon_url() + "/api/move/play/goto_sleep", post=True, timeout=20)
        time.sleep(4.0)
        ask(daemon_url() + "/api/motors/set_mode/disabled", post=True)
    for _ in range(40):
        data, _ = daemon_status()
        if data is not None and (data.get("backend_status") or {}).get("motor_control_mode") == "disabled":
            print("The robot sleeps and its servos are limp.")
            return True
        time.sleep(0.5)
    print("The servos are still on. Use EMERGENCY STOP in the app or the red button.")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="One look at the whole robot.")
    parser.add_argument("--wait", type=float, metavar="S", help="first wait up to S seconds until it is ready")
    parser.add_argument("--no-report", action="store_true", help="only wait")
    parser.add_argument("--sleep", action="store_true", help="put the robot to sleep and stop")
    args = parser.parse_args()
    if args.sleep:
        return 0 if go_to_sleep() else 1
    if args.wait:
        ready = wait_ready(args.wait)
        if args.no_report:
            return 0 if ready else 1
    return report()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:      # the output went to "head" or a pager that was closed
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(1)
