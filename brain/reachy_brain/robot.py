"""The robot body: Pollen's Reachy Mini daemon running on this board.

Moves go through the daemon's REST API. The live movement (speech sway, listening, breathing) goes
through the daemon's SDK WebSocket (/ws/sdk), the way Pollen's own SDK sends it.

Since 0.5 `online` means that the daemon runs AND drives the servo board. Before, a daemon without
its servo board (loose wire, wrong I2C bus) looked fine although nothing could move; now `problem`
says what is wrong, in words the app can show.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple

import aiohttp

from . import tools
from .alive import Live
from .sway import Offsets

log = logging.getLogger("reachy_brain.robot")

REST_ANTENNAS = (math.radians(-10.0), math.radians(10.0))  # (right, left): Pollen's awake antennas
ANTENNA_HOLD_S = 6.0   # an antenna pose asked for by you or the AI is held this long
MOVE_POLL_S = 0.2      # how often the brain asks whether a move is playing, while it moves the robot
SERVO_BOARD_PROBLEM = (
    "The servo board is not answering, so the robot cannot move. Check its wires and the bus number in "
    "config/servo_calibration.yaml, then restart the daemon (systemctl restart reachy-daemon).")


def daemon_problem(state: str, error: str) -> str:
    """Why the daemon does not drive the servos, in words for the app ("" when it does)."""
    if state == "running":
        return ""
    if state in ("starting", "not_initialized"):
        return "The robot daemon is still starting."
    if any(sign in error for sign in ("Errno 121", "Errno 110", "Errno 6", "Errno 5]", "i2c")):
        return SERVO_BOARD_PROBLEM
    return f"The robot daemon is not driving the servos ({error or state})."


class Robot:
    def __init__(self, daemon_url: str, http: aiohttp.ClientSession) -> None:
        self.base = daemon_url.rstrip("/")
        scheme_rest = self.base[4:] if self.base.startswith("http") else self.base
        self.sdk_ws_url = "ws" + scheme_rest + "/ws/sdk"
        self.http = http
        self.online = False          # the daemon runs and drives the servo board
        self.problem = ""            # why not (for the app)
        self.motors = ""             # "enabled", "disabled", or "" when unknown
        self.refusal = ""            # why the daemon refused to switch the motors on or off
        self.watch_moves = False     # set while the brain drives the antennas and body itself
        self.on_change: Optional[Callable[[bool], None]] = None  # called with True when it came back
        # What the robot was last told to hold; the live movement sways around it.
        self.base_body = 0.0
        self._base_antennas = REST_ANTENNAS
        self._antennas_until = 0.0
        self._moving = False
        self._busy_until = 0.0       # covers the moment between starting a move and the next check
        self._joints = ""            # the daemon's last joint positions, as it sent them
        self._last_antennas: Optional[Tuple[float, float]] = None
        self._last_body: Optional[float] = None
        self._motors_set_at = -10.0  # a pushed status can be a second old: trust our own command
        self._last_move_uuid: Optional[str] = None
        self._outbox: "asyncio.Queue[List[Dict[str, Any]]]" = asyncio.Queue(maxsize=8)
        self._back = asyncio.Event()  # the daemon came back: connect the live link again at once
        self._tasks: Set["asyncio.Task[object]"] = set()
        self._runners: List["asyncio.Task[None]"] = []

    async def start(self) -> None:
        self._runners = [
            asyncio.create_task(self._status_loop()),
            asyncio.create_task(self._sdk_loop()),
            asyncio.create_task(self._move_watch_loop()),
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
        if path.startswith("/api/motors/set_mode"):
            self.refusal = ""  # only a motor request clears it: other requests run in between
        try:
            async with self.http.request(method, self.base + path, json=body,
                                         timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                text = await resp.text()
                if resp.status == 409 and path.startswith("/api/motors/set_mode"):
                    try:
                        self.refusal = str(json.loads(text).get("detail", ""))
                    except (ValueError, AttributeError):
                        pass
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
        self._take_status(await self._request("GET", "/api/daemon/status", timeout=2.0))
        return self.online

    def _take_status(self, data: Optional[dict]) -> None:
        """The daemon's status, asked for here or pushed once a second over the live link."""
        if data is None:
            online, motors, problem = False, "", "The robot daemon is not running on the RDK X5."
        else:
            state = str(data.get("state", "running"))  # a daemon too old to say counts as running
            backend = data.get("backend_status")
            online = state == "running"
            motors = str(backend.get("motor_control_mode", "")) if isinstance(backend, dict) else ""
            problem = daemon_problem(state, str(data.get("error") or ""))
            if online and self.motors and time.monotonic() - self._motors_set_at < 1.5:
                motors = self.motors
        came_back = online and not self.online
        changed = (online, motors, problem) != (self.online, self.motors, self.problem)
        self.online, self.motors, self.problem = online, motors, problem
        if came_back:
            self._back.set()
        if changed and self.on_change is not None:
            self.on_change(came_back)

    async def _status_loop(self) -> None:
        said: Optional[str] = None
        while True:
            await self.check_online()
            now = "online" if self.online else f"not ready: {self.problem}"
            if now != said:
                log.info("Robot daemon at %s: %s", self.base, now)
                said = now
            # Look more often while something is wrong, so the robot moves soon after it is fixed.
            await asyncio.sleep(5.0 if self.online else 2.0)

    async def enable_motors(self) -> bool:
        """Switch the motors on. The PCA9685 robot starts limp (Pollen's robot is already on)."""
        ok = await self._request("POST", "/api/motors/set_mode/enabled") is not None
        if ok:
            self.motors, self._motors_set_at = "enabled", time.monotonic()
        return ok

    async def _enable_then(self, path: str, timeout: float) -> Optional[dict]:
        await self.enable_motors()
        return await self._request("POST", path, timeout=timeout)

    def _rest_pose(self) -> None:
        """Wake-up and sleep end with the body straight and the antennas at rest."""
        self.base_body = 0.0
        self._base_antennas, self._antennas_until = REST_ANTENNAS, 0.0

    def wake_up(self) -> None:
        self._rest_pose()
        self._move_started()
        self._spawn(self._enable_then("/api/move/play/wake_up", 30.0))

    async def play_wake_up(self) -> Optional[dict]:
        """Starts the wake-up move and returns at once (the move keeps playing in the daemon)."""
        self._rest_pose()
        self._move_started()
        return await self._request("POST", "/api/move/play/wake_up", timeout=30.0)

    def go_to_sleep(self) -> None:
        self._rest_pose()
        self._move_started()
        self._spawn(self._request("POST", "/api/move/play/goto_sleep", timeout=30.0))

    def play_move(self, move: str, dataset: str = tools.EMOTIONS_DATASET) -> None:
        self._move_started()
        # The first time a move is played, the daemon may download the dataset, so wait longer.
        self._spawn(self._request("POST", f"/api/move/play/recorded-move-dataset/{dataset}/{move}",
                                  remember_uuid=True, timeout=60.0))

    def stop_move(self) -> None:
        uuid = self._last_move_uuid
        if uuid:
            self._spawn(self._request("POST", "/api/move/stop", {"uuid": uuid}))

    def look(self, yaw_deg: float, pitch_deg: float, duration_s: float = 1.0) -> None:
        """Same target as Pollen's move_head tool: head turned, antennas and body back to 0."""
        self._rest_pose()
        self._move_started()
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
                   wait_free_s: float = 0.0, hold_s: float = ANTENNA_HOLD_S) -> bool:
        """Move only the parts given; the rest stays where it is.

        head_deg is (yaw, pitch, roll), antennas_deg is (right, left), all in degrees. The daemon
        refuses a new move while one is playing, so this can first wait up to wait_free_s for it.
        The antennas hold their pose for hold_s, then the live movement brings them back to rest.
        """
        if wait_free_s > 0:
            await self.wait_until_free(wait_free_s)
        body: dict = {"duration": max(0.1, float(duration_s)), "interpolation": "minjerk"}
        if head_deg is not None:
            yaw, pitch, roll = head_deg
            body["head_pose"] = {"x": 0.0, "y": 0.0, "z": 0.0, "roll": math.radians(roll),
                                 "pitch": math.radians(pitch), "yaw": math.radians(yaw)}
        if antennas_deg is not None:
            pair = (math.radians(antennas_deg[0]), math.radians(antennas_deg[1]))
            body["antennas"] = list(pair)
            self._base_antennas = pair
            self._antennas_until = asyncio.get_running_loop().time() + duration_s + hold_s
        if body_deg is not None:
            body["body_yaw"] = math.radians(body_deg)
            self.base_body = math.radians(body_deg)
        self._move_started()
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
        ok = await self._request("POST", "/api/motors/set_mode/disabled") is not None
        if ok:
            self.motors, self._motors_set_at = "disabled", time.monotonic()
        return ok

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

    # ------------------------------------------------------------------ live movement (SDK WebSocket)

    def held_pose(self) -> Tuple[Tuple[float, float], float]:
        """The antennas and body direction to sway around: the last pose asked for."""
        if self._antennas_until and asyncio.get_running_loop().time() >= self._antennas_until:
            self._base_antennas, self._antennas_until = REST_ANTENNAS, 0.0
        return self._base_antennas, self.base_body

    def present(self) -> Optional[Tuple[Tuple[float, float], float]]:
        """Where the antennas and the body are now, from the daemon's live link (None: unknown)."""
        if not self._joints:
            return None
        try:
            data = json.loads(self._joints)
            right, left = data["antennas_joint_positions"][:2]
            return (float(right), float(left)), float(data["head_joint_positions"][0])
        except (ValueError, KeyError, IndexError, TypeError):
            return None

    def free(self) -> bool:
        """No move is playing, so the antennas and the body may be driven live."""
        return not self._moving and asyncio.get_running_loop().time() >= self._busy_until

    def _move_started(self) -> None:
        try:
            self._busy_until = asyncio.get_running_loop().time() + 2.0 * MOVE_POLL_S
        except RuntimeError:  # no event loop (a unit test)
            pass

    async def _move_watch_loop(self) -> None:
        while True:
            if self.watch_moves and self.online:
                running = await self.running_moves()
                self._moving = bool(running)
            else:
                self._moving = False
            await asyncio.sleep(MOVE_POLL_S)

    def _send(self, messages: List[Dict[str, Any]]) -> None:
        if self._outbox.full():
            try:
                self._outbox.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self._outbox.put_nowait(messages)

    def set_speech_offsets(self, offsets: Offsets) -> None:
        self._send([{"type": "set_speech_offsets", "offsets": [round(float(v), 6) for v in offsets]}])

    def set_live(self, live: Live) -> None:
        """One tick of the live movement: head offsets, and the antennas and body when they are free."""
        messages: List[Dict[str, Any]] = [
            {"type": "set_speech_offsets", "offsets": [round(float(v), 6) for v in live.offsets]}]
        target: Dict[str, Any] = {}
        if live.antennas is None:
            self._last_antennas = self._last_body = None
        else:
            # One servo step is 0.44 degrees; smaller changes would only be extra messages.
            old = self._last_antennas
            if old is None or max(abs(a - b) for a, b in zip(old, live.antennas)) > 0.004:
                self._last_antennas = live.antennas
                target["antennas"] = [round(float(v), 4) for v in live.antennas]
        if live.body is not None and (self._last_body is None or abs(live.body - self._last_body) > 0.004):
            self._last_body = live.body
            target["body_yaw"] = round(float(live.body), 4)
        if target:
            messages.append({"type": "set_full_target", **target})
        self._send(messages)

    async def _sdk_loop(self) -> None:
        delay = 2.0
        while True:
            self._back.clear()
            try:
                async with self.http.ws_connect(self.sdk_ws_url, heartbeat=20) as ws:
                    log.info("Live movement connected to the daemon")
                    delay = 2.0
                    reader = asyncio.create_task(self._read_incoming(ws))
                    getter: Optional["asyncio.Task[List[Dict[str, Any]]]"] = None
                    try:
                        while True:
                            getter = asyncio.create_task(self._outbox.get())
                            # The reader ends as soon as the daemon stops, even when nothing is sent.
                            await asyncio.wait({getter, reader}, return_when=asyncio.FIRST_COMPLETED)
                            if not getter.done():
                                break
                            for message in getter.result():
                                await ws.send_str(json.dumps(message))
                    finally:
                        reader.cancel()
                        if getter is not None:
                            getter.cancel()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # daemon not running yet, restarted, ...
                log.debug("Live movement link: %s", e)
            self._joints = ""
            while not self._outbox.empty():  # drop what was queued while disconnected
                self._outbox.get_nowait()
            try:
                await asyncio.wait_for(self._back.wait(), delay)  # at once when the daemon is back
                delay = 2.0
            except asyncio.TimeoutError:
                delay = min(delay * 2.0, 15.0)
            if self.online:
                await self.check_online()  # the link dropped: is the daemon still there?

    async def _read_incoming(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """The daemon pushes its joints 50 times a second and its status once a second."""
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            kind = msg.data[:60]
            if '"joint_positions"' in kind:
                self._joints = msg.data  # read only when a move has just ended
            elif '"daemon_status"' in kind:
                try:
                    self._take_status(json.loads(msg.data))
                except ValueError:
                    pass

    # ------------------------------------------------------------------ tools

    def execute_tool(self, name: str, args: dict) -> dict:
        """Runs one tool and answers at once; the moves themselves run in the background."""
        offline = not self.online

        def done(message: str) -> dict:
            return {"result": f"Nothing moved. {self.problem}".strip() if offline else message}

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
