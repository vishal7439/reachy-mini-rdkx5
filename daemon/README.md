# Pollen's daemon with a PCA9685 servo backend

The real Reachy Mini drives Dynamixel motors. This clone uses nine MG90S hobby servos on a PCA9685 board instead, so it needs a different backend. Pollen's own daemon (`reachy_mini` 1.15.1) still runs everything else unchanged: the kinematics, `wake_up`, `goto_sleep`, the emotions, the dances and its HTTP API.

| File | What it does |
|---|---|
| `pca9685_backend.py` | `PCA9685Backend` extends Pollen's mockup-simulation backend. Fifty times a second it turns the daemon's nine joint angles into servo pulses and writes only the ones that changed to the PCA9685 over I2C. |
| `run_daemon.py` | Starts Pollen's daemon with `PCA9685Backend` in place of the mockup simulation. Pollen's package is not modified. |
| `requirements.txt` | The pinned versions of Pollen's package and `smbus2`. |
| `../config/servo_calibration.yaml` | For each joint: PCA9685 channel, centre pulse, direction, zero angle and limits. |
| `../brain/scripts/reachy-daemon.service` | Starts the daemon at boot. |

## Wiring

| PCA9685 | RDK X5 40-pin header or supply |
|---|---|
| VCC | Pin 1 (3.3 V) |
| SDA | Pin 3 (I2C5 SDA) |
| SCL | Pin 5 (I2C5 SCL) |
| GND | Pin 6 (GND) |
| V+ and GND (screw terminal) | A separate 5 V supply for the servos, with its ground joined to the X5's. Nine servos moving together need 6 A or more. Add 1000 µF across V+ and GND. |

| Channel | Servo |
|---|---|
| 0 | Body rotation |
| 1 to 6 | Neck (Stewart platform) servos 1 to 6 |
| 7 | Right antenna |
| 8 | Left antenna |

Check the board: `i2cdetect -y 5` shows `40` (the PCA9685) and `70` (its all-call address). If they show up on bus 0 instead (`i2cdetect -y 0`), the module is wired to pins 27 and 28: swap the wires, or set `bus: 0` in `../config/servo_calibration.yaml`.

Servo current must never flow through the X5. Its header can give only about 1 A.

## Install (as `sunrise`, in `~/reachy-mini-rdkx5`)

Pollen's daemon needs Python 3.11 or newer, and RDK OS has 3.10, so the daemon gets its own Python 3.12 through uv:

```bash
sudo apt install -y libgirepository1.0-dev libcairo2-dev pkg-config gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0
python3 -m pip install --user uv
~/.local/bin/uv venv --python 3.12 daemon/.venv
~/.local/bin/uv pip install --python daemon/.venv/bin/python -r daemon/requirements.txt
```

## Test one servo first

Before the daemon, sweep each channel on its own. The servo moves gently between 1000 and 2000 µs, then goes limp:

```bash
daemon/.venv/bin/python tools/servo_sweep.py --channel 0
```

Do this before assembly only. On the finished robot, single neck servos would push against each other.

## Run the daemon

```bash
daemon/.venv/bin/python daemon/run_daemon.py --headless --no-media --no-nfc --no-wake-up-on-start --fastapi-host 127.0.0.1 --fastapi-port 8100
```

In a second terminal, switch the motors on and play Pollen's moves:

```bash
curl -s -X POST http://127.0.0.1:8100/api/motors/set_mode/enabled; echo
curl -s -X POST http://127.0.0.1:8100/api/move/play/wake_up; echo
curl -s -X POST http://127.0.0.1:8100/api/move/play/goto_sleep; echo
```

The emotions come from Pollen's dataset on Hugging Face. The first time, the daemon downloads it (175 files) into the `sunrise` user's Hugging Face cache; after that they play offline.

To start the daemon at boot, see `../brain/README.md`. It installs the daemon's service together with the brain's.

Pollen's daemon sends anonymous usage data to Pollen's PostHog account unless you turn it off: add `Environment=REACHY_MINI_TELEMETRY=off` under `[Service]` in `/etc/systemd/system/reachy-daemon.service`, then `sudo systemctl daemon-reload && sudo systemctl restart reachy-daemon`.

## Safety in the backend

- **Limp at start:** the servos stay limp until the motors are switched on, because the daemon starts with motor mode `Disabled`.
- **Limp when stopped:** switching the motors off, or stopping the daemon, makes every servo limp and puts the PCA9685 to sleep. The PCA9685 would otherwise keep repeating its last pulses on its own.
- **A limp robot stays limp:** Pollen's daemon normally lifts the head and puts the robot to sleep when it stops. This backend does that only when the motors are on, so nothing moves by itself after an emergency stop.
- **No late pulses:** the motor mode is switched before the servos and checked again before every pulse. Until 23 December a pulse that was already on its way could switch a servo back on after an emergency stop.
- **Loose wires:** twice a second the backend asks the PCA9685 whether it is still there. After a short interruption it carries on. After more than a second the motors go off, and requests to move are refused with HTTP 409 and the reason, until the wire is back. After a dip in its 3.3 V supply, the board is set up again within half a second.
- **Clamped:** every angle is clamped to its calibrated limits: ±80° for the body and antennas, ±85° of servo travel for the neck.
- **Speed-limited** to 180°/s.

A hardware e-stop button in the servo supply's + lead stops the servos at once, whatever the software does. The app's EMERGENCY STOP button also makes them limp, but only while the X5, the brain and the daemon are running. The software cannot see the button, so before releasing it, press the app's EMERGENCY STOP first, then release the button, then press **Wake up** (see [the technical guide](../docs/technical-guide.md#62-releasing-the-hardware-e-stop-safely)).

## Calibration

`servo_deg = direction × (joint_deg − zero_deg)`, then `pulse_us = center_us + servo_deg × 11.11`.

`zero_deg` is each joint's angle in Pollen's neutral pose: ±35.9° for the neck servos, 0° for the rest. In that pose every servo sits at its centre pulse, so fit the horns while the servos hold centre. `direction` and `center_us` are tuned per servo during assembly.
