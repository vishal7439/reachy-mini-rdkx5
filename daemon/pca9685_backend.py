"""PCA9685 backend for Pollen's Reachy Mini daemon: hobby servos instead of Dynamixel motors.

It extends Pollen's mockup simulation backend, which already runs the kinematics, moves,
emotions and dances. Fifty times a second the daemon's 9 joint angles (body rotation,
stewart_1..6, right and left antenna) are turned into servo pulses with
config/servo_calibration.yaml and written to the PCA9685 over I2C.

Hobby servos report nothing back, so the "present" position is the commanded one.
Safety: every angle is clamped to its calibrated limits and speed-limited; motors
"disabled" (or the daemon stopping) makes every servo limp and puts the PCA9685 to sleep.

Loose wires (added 23 December 2026): twice a second the backend checks that the PCA9685 still
answers. A PCA9685 that lost its power for a moment comes back asleep, so it is set up again. When
it is away for longer than a second the motors are switched off, and requests to switch them on (or
off) are refused with the reason, until the wire is back. Nothing has to be restarted.

A limp robot stays limp: Pollen's daemon switches the motors on and lifts the head before it puts
the robot to sleep on its way out. Here it does that only when the motors are already on, so nothing
moves by itself after an emergency stop, whatever is restarted or shut down.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import yaml
from smbus2 import SMBus

from reachy_mini.daemon.backend.mockup_sim import MockupSimBackend
from reachy_mini.io.protocol import MotorControlMode

log = logging.getLogger("reachy_rdkx5.pca9685")

JOINT_NAMES = ["body_rotation", "stewart_1", "stewart_2", "stewart_3", "stewart_4", "stewart_5",
               "stewart_6", "right_antenna", "left_antenna"]
DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "servo_calibration.yaml"

MODE1, PRESCALE, LED0_ON_L = 0x00, 0xFE, 0x06
SLEEP, AUTO_INCREMENT = 0x10, 0x20   # MODE1 bits
OSC_HZ = 25_000_000
CHECK_S = 0.5        # how often the PCA9685 is asked whether it is still there
GONE_S = 1.0         # away for longer than this: motors off until someone wakes the robot
NOT_ANSWERING = "The servo board is not answering. Check its wires (3.3 V, GND, SDA, SCL)."


class Servo:
    """One joint: degrees in Pollen's frame -> servo angle -> pulse in microseconds.

    servo_deg = direction * (joint_deg - zero_deg), clamped to [min_deg, max_deg];
    pulse_us = center_us + servo_deg * us_per_degree.
    """

    def __init__(self, name: str, conf: Dict[str, Any], us_per_degree: float) -> None:
        self.name = name
        self.channel = int(conf["channel"])
        self.center_us = float(conf.get("center_us", 1500))
        self.direction = 1.0 if float(conf.get("direction", 1)) >= 0 else -1.0
        self.zero_deg = float(conf.get("zero_deg", 0.0))
        self.min_deg = float(conf.get("min_deg", -80))
        self.max_deg = float(conf.get("max_deg", 80))
        self.us_per_degree = float(conf.get("us_per_degree", us_per_degree))
        self.last_deg: Optional[float] = None    # last commanded servo angle

    def servo_deg(self, joint_deg: float) -> float:
        deg = self.direction * (joint_deg - self.zero_deg)
        return max(self.min_deg, min(self.max_deg, deg))

    def pulse_for(self, servo_deg: float) -> float:
        return max(500.0, min(2500.0, self.center_us + servo_deg * self.us_per_degree))


class PCA9685Backend(MockupSimBackend):
    """Pollen's mockup simulation, driving real servos through a PCA9685."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        path = Path(os.environ.get("REACHY_SERVO_CONFIG", DEFAULT_CONFIG))
        with open(path) as f:
            cfg = yaml.safe_load(f)
        self.bus_number = int(cfg.get("bus", 5))
        self.address = int(cfg.get("address", 0x40))
        self.max_speed = float(cfg.get("max_speed_deg_s", 180))
        us_per_degree = float(cfg.get("us_per_degree", 2000.0 / 180.0))
        self.servos: List[Servo] = [Servo(n, cfg["servos"][n], us_per_degree) for n in JOINT_NAMES]
        self._lock = threading.Lock()
        self._bus = SMBus(self.bus_number)
        freq = float(cfg.get("frequency_hz", 50))
        self._prescale = round(OSC_HZ / (4096 * freq)) - 1
        self._period_us = 1e6 * (self._prescale + 1) * 4096 / OSC_HZ
        self._write_errors = 0
        self._last_update = time.monotonic()
        self._next_check = self._last_update + CHECK_S
        self._gone_since: Optional[float] = None    # set while the PCA9685 does not answer
        self._pulses: Dict[int, int] = {}
        with self._lock:
            self._set_up_board_locked()
        # Start limp: servos only move after the motors are enabled (REST, wake-up on start).
        self._motor_control_mode = MotorControlMode.Disabled
        log.info("PCA9685 at 0x%02X on I2C bus %d, %.0f Hz, servos limp until enabled",
                 self.address, self.bus_number, 1e6 / self._period_us)

    # ------------------------------------------------------------------ hardware

    def _set_up_board_locked(self) -> None:
        """Prescaler, every output off, awake. Raises OSError when the board does not answer."""
        self._bus.write_byte_data(self.address, MODE1, SLEEP)             # sleep to set the prescaler
        self._bus.write_byte_data(self.address, PRESCALE, self._prescale)
        # Auto-increment before the outputs: after a power loss it is off, and a block write without
        # it would land in one register. The chip still sleeps, so no pulse goes out yet.
        self._bus.write_byte_data(self.address, MODE1, SLEEP | AUTO_INCREMENT)
        self._limp_all_locked()                                           # outputs off before waking
        self._bus.write_byte_data(self.address, MODE1, AUTO_INCREMENT)    # wake
        time.sleep(0.001)
        self._bus.write_byte_data(self.address, MODE1, 0x80 | AUTO_INCREMENT)   # restart PWM

    def _write_channel_locked(self, channel: int, on_off: List[int]) -> bool:
        try:
            self._bus.write_i2c_block_data(self.address, LED0_ON_L + 4 * channel, on_off)
            return True
        except OSError as e:
            self._write_errors += 1
            if self._write_errors in (1, 10) or self._write_errors % 500 == 0:
                log.warning("PCA9685 write failed (%d so far): %s", self._write_errors, e)
            return False

    def _limp_all_locked(self) -> bool:
        """Every servo limp. False when the board did not take it."""
        done = True
        for servo in self.servos:
            done = self._write_channel_locked(servo.channel, [0, 0, 0, 0x10]) and done   # full off
            servo.last_deg = None
        self._pulses.clear()
        return done

    def _check_board(self, now: float) -> None:
        """Is the PCA9685 still there, and still set up? See the note about loose wires above."""
        if now < self._next_check:
            return
        self._next_check = now + CHECK_S
        with self._lock:
            try:
                mode1 = self._bus.read_byte_data(self.address, MODE1)
                was_reset = bool(mode1 & SLEEP) or not mode1 & AUTO_INCREMENT
                if was_reset:
                    self._set_up_board_locked()
            except OSError as e:
                if self._gone_since is None:
                    self._gone_since = now
                    log.error("%s (%s)", NOT_ANSWERING, e)
                gone, was_reset = now - self._gone_since, False
            else:
                gone = 0.0
                if self._gone_since is not None or was_reset:
                    log.warning("The servo board is back%s", " and was set up again" if was_reset else "")
                    self._gone_since = None
                    self._pulses.clear()          # send every pulse again
                    if self._motor_control_mode != MotorControlMode.Enabled:
                        self._limp_all_locked()   # it may have kept its last pulses all the time
        if gone >= GONE_S and self._motor_control_mode == MotorControlMode.Enabled:
            log.error("Servo board away for %.0f s: motors off until the robot is woken again", gone)
            self._motor_control_mode = MotorControlMode.Disabled

    def _drive(self, head: np.ndarray, antennas: Optional[np.ndarray]) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.0, now - self._last_update))
        self._last_update = now
        self._check_board(now)
        if self._motor_control_mode != MotorControlMode.Enabled or self._gone_since is not None:
            return
        joints = list(np.asarray(head, dtype=float))
        joints += list(np.asarray(antennas, dtype=float)) if antennas is not None else [
            float(v) for v in self._antenna_joint_positions]
        step = self.max_speed * dt
        with self._lock:
            # Look again now that the lock is ours: the motors may have been switched off while this
            # thread waited for it, and one more pulse would switch a limp servo on again.
            if self._motor_control_mode != MotorControlMode.Enabled:
                return
            for servo, rad in zip(self.servos, joints):
                deg = servo.servo_deg(math.degrees(rad))
                if servo.last_deg is not None and step > 0:
                    deg = max(servo.last_deg - step, min(servo.last_deg + step, deg))
                servo.last_deg = deg
                ticks = max(0, min(4095, round(servo.pulse_for(deg) / self._period_us * 4096)))
                if self._pulses.get(servo.channel) != ticks:
                    if self._write_channel_locked(servo.channel, [0, 0, ticks & 0xFF, ticks >> 8]):
                        self._pulses[servo.channel] = ticks

    # ------------------------------------------------------------------ backend hooks

    def update_head_kinematics_model(self, head_joint_positions: Any = None,
                                     antennas_joint_positions: Any = None) -> None:
        super().update_head_kinematics_model(head_joint_positions, antennas_joint_positions)
        head = head_joint_positions if head_joint_positions is not None else self._head_joint_positions
        self._drive(head, antennas_joint_positions)

    def set_motor_control_mode(self, mode: MotorControlMode) -> None:
        if mode == MotorControlMode.GravityCompensation:
            mode = MotorControlMode.Disabled   # hobby servos can't do it: go limp instead
        if mode == MotorControlMode.Enabled and self._gone_since is not None:
            raise ValueError(NOT_ANSWERING)    # the API answers 409 with this text
        super().set_motor_control_mode(mode)   # first the mode, then the servos: see _drive
        if mode != MotorControlMode.Enabled:
            with self._lock:
                limp = self._limp_all_locked()
            if not limp:
                # Its power may still be on, and then it repeats its last pulses: never say "limp".
                log.error("%s The servos may still hold their position.", NOT_ANSWERING)
                raise ValueError(NOT_ANSWERING + " The servos may still hold their position.")
        log.info("Servos %s", "enabled" if mode == MotorControlMode.Enabled else "limp")

    async def reset_to_sleep(self) -> None:
        """Called when the daemon stops. Never wakes a limp robot (see the note at the top)."""
        if self._motor_control_mode != MotorControlMode.Enabled:
            log.info("The servos are already limp: stopping without a move")
            return
        await super().reset_to_sleep()

    def close(self) -> None:
        with self._lock:
            try:
                self._limp_all_locked()
                self._bus.write_byte_data(self.address, MODE1, 0x10)   # PCA9685 asleep
            except OSError:
                pass
            self._bus.close()
        log.info("Servos limp, PCA9685 asleep")
        super().close()
