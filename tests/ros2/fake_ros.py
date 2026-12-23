"""Minimal stand-ins for rclpy and the message packages, enough to run the nodes' Python code."""
import sys
import time
import types
from types import SimpleNamespace as NS

PARAMS = {}          # node name -> {param: value} overrides (like --params-file)


class Msg:
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


def _stamp():
    t = time.time()
    return NS(sec=int(t), nanosec=int((t % 1) * 1e9))


class Header:
    def __init__(self):
        self.stamp = NS(sec=0, nanosec=0)
        self.frame_id = ""


class Vector3Stamped:
    def __init__(self):
        self.header = Header()
        self.vector = NS(x=0.0, y=0.0, z=0.0)


class JointState:
    def __init__(self):
        self.header = Header()
        self.name, self.position = [], []


class Imu:
    def __init__(self):
        self.header = Header()
        self.orientation_covariance = [0.0] * 9
        self.angular_velocity = NS(x=0.0, y=0.0, z=0.0)
        self.linear_acceleration = NS(x=0.0, y=0.0, z=0.0)


class String(Msg):
    def __init__(self, data=""):
        self.data = data


class Bool(Msg):
    def __init__(self, data=False):
        self.data = data


class PerceptionTargets:
    def __init__(self):
        self.header = Header()
        self.targets = []


class Publisher:
    def __init__(self, topic):
        self.topic, self.sent = topic, []

    def publish(self, msg):
        self.sent.append(msg)


class Logger:
    def info(self, m): print("  [info]", m)
    def warning(self, m): print("  [warn]", m)
    def error(self, m): print("  [error]", m)


class Node:
    def __init__(self, name):
        self._name = name
        self.pubs, self.subs, self.srvs, self.timers = {}, {}, {}, []

    def declare_parameter(self, name, default):
        val = PARAMS.get(self._name, {}).get(name, default)
        if default is not None and type(val) is not type(default) and not (isinstance(default, float) and isinstance(val, int) and False):
            raise TypeError(f"{self._name}.{name}: declared {type(default).__name__}, got {type(val).__name__}")
        return NS(value=val)

    def create_publisher(self, typ, topic, qos):
        p = Publisher(topic); self.pubs[topic] = p; return p

    def create_subscription(self, typ, topic, cb, qos):
        self.subs.setdefault(topic, []).append(cb)

    def create_service(self, typ, name, cb):
        self.srvs[name] = cb

    def create_timer(self, period, cb):
        self.timers.append((period, cb))

    def get_logger(self):
        return Logger()

    def get_clock(self):
        return NS(now=lambda: NS(to_msg=_stamp))

    def destroy_node(self):
        pass


def install():
    def mod(name, **attrs):
        m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m
    mod("rclpy", init=lambda *a, **k: None, spin=lambda n: None, ok=lambda: False, shutdown=lambda: None)
    mod("rclpy.node", Node=Node)
    mod("rclpy.qos", qos_profile_sensor_data="sensor_data")
    mod("geometry_msgs"); mod("geometry_msgs.msg", Vector3Stamped=Vector3Stamped)
    mod("sensor_msgs"); mod("sensor_msgs.msg", JointState=JointState, Imu=Imu)
    mod("std_msgs"); mod("std_msgs.msg", String=String, Bool=Bool)
    mod("std_srvs"); mod("std_srvs.srv", Trigger=object, SetBool=object)
    mod("ai_msgs"); mod("ai_msgs.msg", PerceptionTargets=PerceptionTargets)
