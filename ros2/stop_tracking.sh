#!/bin/bash
# Stops the tracking launch and everything it started. The head stays where it is; the servo
# daemon and the voice brain keep running. For an emergency, use the app's red button or:
#   ros2 service call /reachy/emergency_stop std_srvs/srv/Trigger
pkill -INT -f "reachy_tracking.launch.py" && sleep 3
pkill -f "reachy_ros/(reachy_bridge|brain_bridge|imu_node|person_tracker)\.py" 2>/dev/null
pkill -f "/opt/tros/humble/lib/(mipi_cam|dnn_node_example|websocket|hobot_codec)/" 2>/dev/null
sleep 1
if pgrep -f "reachy_ros/|/opt/tros/humble/lib/(mipi_cam|dnn_node_example)/" >/dev/null; then
  echo "Some parts are still running:"; pgrep -af "reachy_ros/|/opt/tros/humble/lib/(mipi_cam|dnn_node_example)/"
else
  echo "Tracking stopped."
fi
