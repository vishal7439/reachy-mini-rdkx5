"""Camera + YOLOv8 on the BPU + the Reachy Mini ROS 2 nodes, in one launch.

Run it with ../start_tracking.sh (it sets CAM_TYPE=mipi and the YOLO config folder).
Arguments: image_width, image_height, yolo_config, with_camera, with_imu, with_tracker.
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODES = os.path.join(ROOT, "reachy_ros")
PARAMS = os.path.join(ROOT, "config", "reachy_ros.yaml")


def node(script, extra=(), condition=None):
    return ExecuteProcess(
        cmd=["python3", "-u", os.path.join(NODES, script), "--ros-args", "--params-file", PARAMS, *extra],
        output="screen", name=script[:-3], condition=condition)


def generate_launch_description():
    width = LaunchConfiguration("image_width")
    height = LaunchConfiguration("image_height")
    yolo = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(
            get_package_share_directory("dnn_node_example"), "launch", "dnn_node_example.launch.py")),
        launch_arguments={
            "dnn_example_config_file": LaunchConfiguration("yolo_config"),
            "dnn_example_image_width": width,
            "dnn_example_image_height": height,
        }.items(),
        condition=IfCondition(LaunchConfiguration("with_camera")))
    return LaunchDescription([
        DeclareLaunchArgument("image_width", default_value="480"),
        DeclareLaunchArgument("image_height", default_value="272"),
        DeclareLaunchArgument("yolo_config", default_value="config/yolov8workconfig.json"),
        DeclareLaunchArgument("with_camera", default_value="true"),
        DeclareLaunchArgument("with_imu", default_value="true"),
        DeclareLaunchArgument("with_tracker", default_value="true"),
        yolo,
        node("reachy_bridge.py"),
        node("brain_bridge.py"),
        node("imu_node.py", condition=IfCondition(LaunchConfiguration("with_imu"))),
        node("person_tracker.py",
             extra=("-p", ["image_width:=", width], "-p", ["image_height:=", height]),
             condition=IfCondition(LaunchConfiguration("with_tracker"))),
    ])
