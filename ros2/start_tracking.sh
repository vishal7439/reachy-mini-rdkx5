#!/bin/bash
# Starts the camera, YOLOv8 on the BPU and the Reachy Mini ROS 2 nodes.
# Run as root from the RDK Studio terminal. Stop with Ctrl+C, or ./stop_tracking.sh from another terminal.
# Extra arguments go to the launch file, for example: ./start_tracking.sh with_tracker:=false
set -e
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source /opt/tros/humble/setup.bash
export CAM_TYPE=mipi
RUN="$HERE/run"
mkdir -p "$RUN"
cd "$RUN"
if [ ! -d config ]; then
  CFG_FILE=$(find /opt/tros/humble -path '*dnn_node_example*' -iname 'yolov8*workconfig*.json' 2>/dev/null | head -n 1)
  if [ -z "$CFG_FILE" ]; then
    echo "Could not find the YOLOv8 config of dnn_node_example under /opt/tros/humble." >&2
    exit 1
  fi
  cp -r "$(dirname "$CFG_FILE")" ./config
fi
CFG=$(ls config | grep -iE '^yolov8.*workconfig.*\.json$' | grep -viE "seg|pose|obb|cls" | head -n 1)
echo "YOLOv8 config: config/$CFG   (browser view: http://$(hostname -I | awk '{print $1}'):8000)"
exec ros2 launch "$HERE/launch/reachy_tracking.launch.py" yolo_config:="config/$CFG" "$@"
