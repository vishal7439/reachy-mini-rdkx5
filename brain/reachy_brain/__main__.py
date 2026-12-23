"""Start the brain:  python -m reachy_brain --config brain.env"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path
from typing import Optional

import aiohttp
from aiohttp import web

from . import __version__
from .app import Brain, create_app
from .config import Config, load_config
from .offline import OfflineModels
from .robot import Robot

log = logging.getLogger("reachy_brain")


def _default_config_path() -> Optional[Path]:
    for candidate in (Path("brain.env"), Path("/etc/reachy-brain/brain.env")):
        if candidate.exists():
            return candidate
    return None


async def _serve(cfg: Config, env_path: Optional[Path] = None) -> None:
    async with aiohttp.ClientSession() as http:
        robot = Robot(cfg.daemon_url, http)
        models = OfflineModels(cfg)  # always there, so the app can switch to offline at any time
        brain = Brain(cfg, http, robot, models)
        brain.env_path = env_path
        await robot.start()
        brain.start()

        runner = web.AppRunner(create_app(brain, cfg), access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, cfg.listen_host, cfg.listen_port)
        await site.start()
        log.info("Reachy X5 brain %s listening on %s:%s (brain mode: %s)",
                 __version__, cfg.listen_host, cfg.listen_port, cfg.brain_mode)
        log.info("Online brain: Groq (%s); the local Qwen answers when Groq cannot", cfg.groq_model)
        if not cfg.groq_api_key.strip() and cfg.brain_mode != "offline":
            log.warning("GROQ_API_KEY is empty: the online brain is off until you add it to brain.env")
        if not cfg.phone_token:
            log.warning("PHONE_TOKEN is empty: anyone on your Wi-Fi can talk to the brain")

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:  # not on Linux
                pass
        await stop.wait()
        log.info("Stopping")
        await brain.shutdown()
        await robot.stop()
        await runner.cleanup()


def main() -> None:
    parser = argparse.ArgumentParser(prog="reachy_brain",
                                     description="Voice brain of the Reachy Mini clone on the RDK X5.")
    parser.add_argument("--config", type=Path, default=None,
                        help="settings file (default: ./brain.env, then /etc/reachy-brain/brain.env)")
    parser.add_argument("--check", action="store_true",
                        help="print the settings and check the offline models, then exit")
    args = parser.parse_args()

    path = args.config or _default_config_path()
    if args.config is not None and not args.config.exists():
        sys.exit(f"Config file not found: {args.config}")
    cfg = load_config(path)
    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.check:
        print(f"Reachy X5 brain {__version__}")
        print(f"Config file: {path.resolve() if path else '(none, using defaults and environment)'}")
        print(cfg.summary())
        missing = OfflineModels(cfg).missing_files()
        print("Offline models: " + ("all found" if not missing else "missing " + ", ".join(missing)))
        return

    try:
        asyncio.run(_serve(cfg, path))
    except OSError as e:
        sys.exit(f"Could not start: {e}")


if __name__ == "__main__":
    main()
