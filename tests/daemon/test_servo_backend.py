"""The PCA9685 servo backend: emergency stops, loose wires, power dips and a daemon that crashed.

Needs Pollen's package and Python 3.12, so run it with the daemon's own Python:
    daemon/.venv/bin/python -m pytest tests/daemon
Everywhere else these tests are skipped.
"""

import asyncio
import math
import os
import random
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("reachy_mini", reason="needs Pollen's reachy_mini package (the daemon's Python)")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "daemon"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "pretend_i2c"))
os.environ["REACHY_SERVO_CONFIG"] = str(ROOT / "config" / "servo_calibration.yaml")

import numpy as np  # noqa: E402
from smbus2 import CHIP  # noqa: E402

import pca9685_backend  # noqa: E402
from reachy_mini.io.protocol import MotorControlMode as Mode  # noqa: E402

NEUTRAL = [0.0, 0.6266, -0.6266, 0.6266, -0.6266, 0.6266, -0.6266]   # 35.9 degrees: every servo centred


@pytest.fixture
def backend():
    CHIP.present = True
    CHIP.power_on()
    return pca9685_backend.PCA9685Backend(use_audio=False)


def run(backend, seconds, move=0.2):
    """The daemon's 50 Hz loop with a robot that moves all the time."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        wobble = move * math.sin(9.0 * time.monotonic())
        backend._drive(np.array([a + wobble for a in NEUTRAL]), np.array([wobble, -wobble]))
        time.sleep(0.015)


def test_limp_until_enabled_then_all_nine_move(backend):
    run(backend, 0.1)
    assert CHIP.pulses() == {}
    backend.set_motor_control_mode(Mode.Enabled)
    run(backend, 0.1, move=0.0)
    pulses = CHIP.pulses()
    assert len(pulses) == 9 and all(abs(us - 1500) < 6 for us in pulses.values())


def test_every_emergency_stop_leaves_the_servos_limp(backend):
    """Before 23 December 2026 about one stop in three left servos on: a pulse was already on its way."""
    stop = threading.Event()

    def daemon_loop():
        while not stop.is_set():
            run(backend, 0.02)
    thread = threading.Thread(target=daemon_loop, daemon=True)
    thread.start()
    try:
        for _ in range(150):
            backend.set_motor_control_mode(Mode.Enabled)
            time.sleep(0.03 + random.random() * 0.03)
            backend.set_motor_control_mode(Mode.Disabled)
            time.sleep(0.03)
            assert CHIP.pulses() == {}
    finally:
        stop.set()
        thread.join()


def test_a_daemon_that_crashed_leaves_no_pulses_behind():
    CHIP.present = True
    CHIP.power_on()
    CHIP.registers[0] = 0x20
    for channel in range(9):
        CHIP.registers[8 + 4 * channel], CHIP.registers[9 + 4 * channel] = 0x33, 0x01
    assert len(CHIP.pulses()) == 9
    pca9685_backend.PCA9685Backend(use_audio=False)
    assert CHIP.pulses() == {}


def test_a_short_power_dip_heals_by_itself(backend):
    backend.set_motor_control_mode(Mode.Enabled)
    run(backend, 0.1)
    CHIP.power_on()
    assert CHIP.pulses() == {}
    run(backend, 0.8)
    assert len(CHIP.pulses()) == 9


def test_a_loose_wire_switches_the_motors_off_and_says_so(backend):
    backend.set_motor_control_mode(Mode.Enabled)
    run(backend, 0.1)
    CHIP.present = False
    run(backend, 1.9)
    assert backend.get_motor_control_mode() == Mode.Disabled
    with pytest.raises(ValueError, match="servo board is not answering"):
        backend.set_motor_control_mode(Mode.Enabled)
    with pytest.raises(ValueError, match="may still hold their position"):
        backend.set_motor_control_mode(Mode.Disabled)     # never "limp" when it was not confirmed
    CHIP.present = True
    run(backend, 0.8)
    assert CHIP.pulses() == {}                            # back, and limp until someone wakes it
    backend.set_motor_control_mode(Mode.Enabled)
    run(backend, 0.1)
    assert len(CHIP.pulses()) == 9


def test_stopping_the_daemon_never_moves_a_limp_robot(backend):
    """Pollen's daemon lifts the head before its sleep move. After an emergency stop it must not."""
    backend.set_motor_control_mode(Mode.Enabled)
    run(backend, 0.1)
    backend.set_motor_control_mode(Mode.Disabled)
    asyncio.run(backend.reset_to_sleep())
    run(backend, 0.1)
    assert backend.get_motor_control_mode() == Mode.Disabled and CHIP.pulses() == {}


def test_angles_stay_inside_the_calibrated_limits(backend):
    backend.set_motor_control_mode(Mode.Enabled)
    for _ in range(80):
        backend._drive(np.array([3.0] * 7), np.array([-3.0, 3.0]))
        time.sleep(0.01)
    pulses = CHIP.pulses()
    assert max(abs(us - 1500) / 11.11 for us in pulses.values()) <= 85.5
    assert abs(pulses[0] - 1500) / 11.11 <= 80.5
