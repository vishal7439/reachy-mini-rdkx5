#!/bin/bash
# The whole robot in one command, on the RDK X5 (as root, like the RDK Studio terminal, or with sudo):
#   ./robot.sh status            one line for each part; nothing moves
#   ./robot.sh start             servo daemon, offline language model and voice brain
#   ./robot.sh start tracking    the same, plus the camera, YOLOv8 on the BPU and head tracking (ROS 2)
#   ./robot.sh stop              tracking off, the robot goes to sleep, then its servos go limp
#   ./robot.sh off               stop, then all services off (before you unplug it: sudo poweroff)
#   ./robot.sh recover           when something is stuck: everything off and on again in the right order
# In an emergency press the red button on the servo supply, or EMERGENCY STOP in the app.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICES="reachy-daemon llama-server reachy-brain"
VISION_LOG="${REACHY_ROS_LOG:-/tmp/reachy_ros.log}"
PY="$HERE/daemon/.venv/bin/python"; [ -x "$PY" ] || PY=python3

check() { "$PY" "$HERE/tools/robot_check.py" "$@"; }
tracking_runs() { pgrep -af "reachy_tracking.launch.py" | grep -qvE "^[0-9]+ [^ ]*(sh|grep|nohup) "; }
need_root() {
  [ "$(id -u)" = 0 ] || { echo "Run this as root, or with sudo:  sudo ./robot.sh $1"; exit 1; }
}
start_tracking() {
  if tracking_runs; then echo "Tracking is already running."; return; fi
  set -m      # its own process group: Ctrl+C here does not reach it, and stop_tracking.sh's signal does
  nohup "$HERE/ros2/start_tracking.sh" > "$VISION_LOG" 2>&1 < /dev/null &
  set +m
  echo "Tracking starts (about 25 s). Its messages go to $VISION_LOG."
  sleep "${TRACKING_START_S:-25}"
  tracking_runs || { echo "Tracking stopped again. The end of $VISION_LOG:"; tail -n 8 "$VISION_LOG"; }
}

case "${1:-}" in
  status)
    check ;;
  start)
    need_root start
    # shellcheck disable=SC2086
    systemctl start $SERVICES
    if [ "${2:-}" = tracking ]; then check --wait 90 --no-report; start_tracking; check; else check --wait 90; fi ;;
  stop)
    need_root stop
    tracking_runs && "$HERE/ros2/stop_tracking.sh"
    check --sleep ;;
  off)
    need_root off
    tracking_runs && "$HERE/ros2/stop_tracking.sh"
    check --sleep
    systemctl stop reachy-brain llama-server reachy-daemon
    echo "All robot services are off. Switch the servo supply off now, then: sudo poweroff" ;;
  recover)
    need_root recover
    tracking_runs && "$HERE/ros2/stop_tracking.sh"
    systemctl stop reachy-brain
    # shellcheck disable=SC2086
    systemctl reset-failed $SERVICES 2>/dev/null
    systemctl restart reachy-daemon llama-server
    systemctl start reachy-brain
    check --wait 90 ;;
  *)
    sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 1 ;;
esac
