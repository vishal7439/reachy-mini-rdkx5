"""Start Pollen's Reachy Mini daemon with the PCA9685 servo backend.

Pollen's package is not modified: its mockup-simulation backend is swapped for
PCA9685Backend before the daemon starts. All daemon options still work, for example:

    daemon/.venv/bin/python daemon/run_daemon.py --headless --no-media --no-nfc \
        --no-wake-up-on-start --fastapi-host 127.0.0.1 --fastapi-port 8100
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import reachy_mini.daemon.daemon as daemon_module  # noqa: E402

from pca9685_backend import PCA9685Backend  # noqa: E402

daemon_module.MockupSimBackend = PCA9685Backend

from reachy_mini.daemon.app.main import main  # noqa: E402

if __name__ == "__main__":
    if "--mockup-sim" not in sys.argv:
        sys.argv.insert(1, "--mockup-sim")
    main()
