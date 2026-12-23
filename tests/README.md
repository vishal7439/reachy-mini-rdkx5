# Tests

They run on any PC with Python 3.10 or newer. No robot, camera, phone or Groq key is needed: stand-ins play their parts, and nothing goes to the internet.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r tests/requirements.txt
python -m pytest
```

| Folder | What it checks |
|---|---|
| `brain/` | The voice brain with a stand-in daemon, phone, Groq and language model: Groq's limits and the switch to the local model, move tags, voice styles, the live movement, waking up when you talk, and the emergency stop |
| `ros2/` | The tracker's maths (aiming, limits, the IMU gate, the robot's own movement) and the four ROS 2 nodes with a stand-in for `rclpy` |
| `daemon/` | The servo backend inside Pollen's real package, with a simulated PCA9685: 150 emergency stops during moves, loose wires, power dips, and limits |

The `daemon/` tests need Pollen's package, so everywhere else they are skipped. Run them with the daemon's own Python:

```bash
daemon/.venv/bin/python -m pip install pytest      # with uv: uv pip install --python daemon/.venv/bin/python pytest
daemon/.venv/bin/python -m pytest tests/daemon
```

They never open the real I2C bus, so nothing moves even when you run them on the robot.

What was checked on the robot, and how, is in [docs/technical-guide.md](../docs/technical-guide.md#8-performance) and [docs/benchmark.md](../docs/benchmark.md).
