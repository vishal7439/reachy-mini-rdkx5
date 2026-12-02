"""The robot body: Pollen's Reachy Mini daemon running on this board.

Moves go through the daemon's REST API (the same endpoints the phone app used directly), and the
speech head sway goes through the daemon's SDK WebSocket (/ws/sdk), the way Pollen's own SDK sends it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
from typing import Awaitable, List, Optional, Set, Tuple

import aiohttp

from . import tools
from .sway import Offsets

log = logging.getLogger("reachy_brain.robot")


class Robot:
    def __init__(self, daemon_url: str, http: aiohttp.ClientSession) -> None:
        self.base = daemon_url.rstrip("/")
        scheme_rest = self.base[4:] if self.base.startswith("http") else self.base
        self.sdk_ws_url = "ws" + scheme_rest + "/ws/sdk"
        self.http = http
        self.online = False
        self._last_move_uuid: Optional[str] = None
        self._offsets: "asyncio.Queue[Offsets]" = asyncio.Queue(maxsize=8)
        self._tasks: Set["asyncio.Task[object]"] = set()
        self._runners: List["asyncio.Task[None]"] = []

    async def start(self) -> None:
        self._runners = [
            asyncio.create_task(self._status_loop()),
            asyncio.create_task(self._sdk_loop()),
        ]

    async def stop(self) -> None:
        pending = self._runners + list(self._tasks)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    # ------------------------------------------------------------------ REST

    def _spawn(self, coro: Awaitable[object]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _request(self, method: str, path: str, body: Optional[dict] = None,
                       remember_uuid: bool = False, timeout: float = 5.0) -> Optional[dict]:
        try:
            async with self.http.request(method, self.base + path, json=body,
                                         timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    log.warning("Daemon %s %s -> HTTP %s %s", method, path, resp.status, text[:200])
                    return None
                data = json.loads(text) if text.strip() else {}
                if remember_uuid and isinstance(data, dict) and data.get("uuid"):
                    self._last_move_uuid = str(data["uuid"])
                return data if isinstance(data, dict) else {"value": data}
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            log.debug("Daemon %s %s failed: %s", method, path, e)
            return None

    async def check_online(self) -> bool:
        self.online = await self._request("GET", "/api/daemon/status", timeout=2.0) is not None
        return self.online

    async def _status_loop(self) -> None:
        was_online: Optional[bool] = None
        while True:
            online = await self.check_online()
            if online != was_online:
                log.info("Robot daemon %s at %s", "online" if online else "not reachable", self.base)
                was_online = online
            await asyncio.sleep(5.0)

    async def enable_motors(self) -> bool:
        """Switch the motors on. The PCA9685 robot starts limp (Pollen's robot is already on)."""
        return await self._request("POST", "/api/motors/set_mode/enabled") is not None

    async def _enable_then(self, path: str, timeout: float) -> Optional[dict]:
        await self.enable_motors()
        return await self._request("POST", path, timeout=timeout)

    def wake_up(self) -> None:
        self._spawn(self._enable_then("/api/move/play/wake_up", 30.0))

    async def play_wake_up(self) -> Optional[dict]:
        """Starts the wake-up move and returns at once (the move keeps playing in the daemon)."""
        return await self._request("POST", "/api/move/play/wake_up", timeout=30.0)

    def go_to_sleep(self) -> None:
        self._spawn(self._request("POST", "/api/move/play/goto_sleep", timeout=30.0))

    def play_move(self, move: str, dataset: str = tools.EMOTIONS_DATASET) -> None:
        # The first time a move is played, the daemon may download the dataset, so wait longer.
        self._spawn(self._request("POST", f"/api/move/play/recorded-move-dataset/{dataset}/{move}",
                                  remember_uuid=True, timeout=60.0))

    def stop_move(self) -> None:
        uuid = self._last_move_uuid
        if uuid:
            self._spawn(self._request("POST", "/api/move/stop", {"uuid": uuid}))

    def look(self, yaw_deg: float, pitch_deg: float, duration_s: float = 1.0) -> None:
        """Same target as Pollen's move_head tool: head turned, antennas and body back to 0."""
        body = {
            "head_pose": {"x": 0.0, "y": 0.0, "z": 0.0, "roll": 0.0,
                          "pitch": math.radians(pitch_deg), "yaw": math.radians(yaw_deg)},
            "antennas": [0.0, 0.0],
            "body_yaw": 0.0,
            "duration": duration_s,
            "interpolation": "minjerk",
        }
        self._spawn(self._request("POST", "/api/move/goto", body, remember_uuid=True))

    def set_tracking(self, enabled: bool) -> None:
        path = "/api/media/tracking/enable" if enabled else "/api/media/tracking/disable"
        self._spawn(self._request("POST", path))

    async def test_nod(self) -> bool:
        """Checks the daemon, then plays Pollen's "yes1" nod."""
        if await self.check_online():
            await self.enable_motors()
            self.play_move("yes1")
            return True
        return False

    # ------------------------------------------------------------------ manual control (the app's buttons)

    async def goto(self, head_deg: Optional[Tuple[float, float, float]] = None,
                   antennas_deg: Optional[Tuple[float, float]] = None,
                   body_deg: Optional[float] = None, duration_s: float = 0.8,
                   wait_free_s: float = 0.0) -> bool:
        """Move only the parts given; the rest stays where it is.

        head_deg is (yaw, pitch, roll), antennas_deg is (right, left), all in degrees. The daemon
        refuses a new move while one is playing, so this can first wait up to wait_free_s for it.
        """
        if wait_free_s > 0:
            await self.wait_until_free(wait_free_s)
        body: dict = {"duration": max(0.1, float(duration_s)), "interpolation": "minjerk"}
        if head_deg is not None:
            yaw, pitch, roll = head_deg
            body["head_pose"] = {"x": 0.0, "y": 0.0, "z": 0.0, "roll": math.radians(roll),
                                 "pitch": math.radians(pitch), "yaw": math.radians(yaw)}
        if antennas_deg is not None:
            body["antennas"] = [math.radians(antennas_deg[0]), math.radians(antennas_deg[1])]
        if body_deg is not None:
            body["body_yaw"] = math.radians(body_deg)
        return await self._request("POST", "/api/move/goto", body, remember_uuid=True) is not None

    async def running_moves(self) -> Optional[List[str]]:
        data = await self._request("GET", "/api/move/running", timeout=2.0)
        if data is None:
            return None
        items = data.get("value", [])
        return [str(i["uuid"]) for i in items if isinstance(i, dict) and i.get("uuid")]

    async def wait_until_free(self, timeout_s: float) -> bool:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout_s
        while True:
            if not await self.running_moves():
                return True
            if loop.time() >= end:
                return False
            await asyncio.sleep(0.3)

    async def stop_all_moves(self) -> int:
        running = await self.running_moves() or []
        for uuid in running:
            await self._request("POST", "/api/move/stop", {"uuid": uuid})
        self._last_move_uuid = None
        return len(running)

    async def disable_motors(self) -> bool:
        return await self._request("POST", "/api/motors/set_mode/disabled") is not None

    async def emergency_stop(self) -> bool:
        """Servos limp first (that is what makes it safe), then cancel whatever move was playing."""
        limp = await self.disable_motors()
        await self.stop_all_moves()
        return limp

    async def list_moves(self, dataset: str = tools.EMOTIONS_DATASET) -> Optional[List[str]]:
        """Every move in a recorded-move dataset, as the daemon has it (from its local cache)."""
        data = await self._request("GET", f"/api/move/recorded-move-datasets/list/{dataset}", timeout=30.0)
        moves = data.get("value") if data is not None else None
        if not isinstance(moves, list):
            return None
        return sorted(str(m) for m in moves)

    # ------------------------------------------------------------------ speech sway (SDK WebSocket)

    def set_speech_offsets(self, offsets: Offsets) -> None:
        if self._offsets.full():
            try:
                self._offsets.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self._offsets.put_nowait(offsets)

    async def _sdk_loop(self) -> None:
        delay = 2.0
        while True:
            try:
                async with self.http.ws_connect(self.sdk_ws_url, heartbeat=20) as ws:
                    log.info("Head sway connected to the daemon")
                    delay = 2.0
                    reader = asyncio.create_task(self._discard_incoming(ws))
                    try:
                        while not ws.closed:
                            offsets = await self._offsets.get()
                            await ws.send_str(json.dumps({
                                "type": "set_speech_offsets",
                                "offsets": [round(float(v), 6) for v in offsets],
                            }))
                    finally:
                        reader.cancel()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # daemon not running yet, restarted, ...
                log.debug("Head sway link: %s", e)
            while not self._offsets.empty():  # drop sway queued while disconnected
                self._offsets.get_nowait()
            await asyncio.sleep(delay)
            delay = min(delay * 2.0, 15.0)

    @staticmethod
    async def _discard_incoming(ws: aiohttp.ClientWebSocketResponse) -> None:
        async for _ in ws:  # the daemon pushes status messages; we do not need them
            pass

    # ------------------------------------------------------------------ tools

    def execute_tool(self, name: str, args: dict) -> dict:
        """Runs one tool and answers at once; the moves themselves run in the background."""
        offline = not self.online

        def done(message: str) -> dict:
            return {"result": "The robot body is not connected, so nothing moved." if offline else message}

        if name == "play_emotion":
            move = tools.resolve_emotion(str(args.get("emotion", "")))
            self.play_move(move)
            return done(f"playing {move}")
        if name in ("stop_emotion", "stop_dance"):
            self.stop_move()
            return done("stopped")
        if name == "dance":
            move = random.choice(tools.INTENT_TO_MOVES["dance"])
            self.play_move(move)
            return done("dancing")
        if name == "move_head":
            direction = str(args.get("direction", "front"))
            yaw, pitch = tools.HEAD_DIRECTIONS.get(direction, tools.HEAD_DIRECTIONS["front"])
            self.look(yaw, pitch)
            return done(f"looking {direction}")
        if name == "head_tracking":
            raw = args.get("enabled", True)
            enabled = raw.strip().lower() in ("true", "1", "yes", "on") if isinstance(raw, str) else bool(raw)
            self.set_tracking(enabled)
            return done("following" if enabled else "stopped following")
        if name == "go_to_sleep":
            self.go_to_sleep()
            return done("going to sleep")
        if name == "idle_do_nothing":
            return {"result": "ok"}
        return {"error": f"unknown tool {name}"}
