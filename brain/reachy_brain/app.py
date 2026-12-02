"""The brain service: the phone link, the online and offline brains, and the robot, tied together.

HTTP and WebSocket endpoints (port 8765 by default):
    GET  /            plain-text "running" page, handy for a browser check
    GET  /status      JSON status (brain mode, robot reachable, last error)
    POST /test_robot  plays Pollen's "yes1" nod
    GET  /phone       WebSocket for the phone app (see PROTOCOL.md)
    GET  /mode        the brain mode chosen in the app or brain.env: auto, online or offline
    POST /mode        switch it, e.g. POST /mode?mode=offline (saved in brain.env)
    POST /action      a button of the app, e.g. POST /action?name=nod or ?name=head&direction=left
    GET  /moves       every recorded move the robot can play (for the app's buttons)
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import aiohttp
import numpy as np
from aiohttp import web

from . import __version__, tools
from .audio import PHONE_OUT_RATE, float_to_pcm16
from .config import Config
from .gemini import GeminiFailure, GeminiLive
from .offline import OfflineConversation, OfflineModels
from .robot import Robot
from .sway import SpeechSway
from .wake import WakeWord

log = logging.getLogger("reachy_brain")

BRAIN_MODES = ("auto", "online", "offline")
ANTENNAS_UP_DEG = (-10.0, 10.0)  # (right, left): Pollen's awake antennas
WAKE_MUTE_S = 0.45                # the mic is ignored while the wake beep plays
ESTOP_MESSAGE = "Emergency stop is on. Press Wake up to use the robot again."
NOT_TALKING = "Connected; not talking"
ACTIONS = ("wake_up", "motors_on", "sleep", "stop", "nod", "play_move", "play_emotion", "dance",
           "head", "body", "antennas")  # plus emergency_stop and listen, which need no robot check
_MOVE_NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,48}$")


def _clamp(value: Any, low: float, high: float, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(number):
        return default
    return max(low, min(high, number))


def _ok(message: str) -> Dict[str, Any]:
    return {"ok": True, "message": message}


def _fail(message: str) -> Dict[str, Any]:
    return {"ok": False, "error": message}


def wake_beep_pcm() -> bytes:
    """A short rising two-tone beep (24 kHz PCM16) that says "I'm listening"."""
    parts = []
    for freq, seconds in ((880.0, 0.09), (1320.0, 0.12)):
        n = int(PHONE_OUT_RATE * seconds)
        t = np.arange(n) / PHONE_OUT_RATE
        tone = 0.35 * np.sin(2 * np.pi * freq * t)
        fade = int(0.01 * PHONE_OUT_RATE)
        ramp = np.linspace(0.0, 1.0, fade)
        tone[:fade] *= ramp
        tone[-fade:] *= ramp[::-1]
        parts += [tone, np.zeros(int(0.02 * PHONE_OUT_RATE))]
    return float_to_pcm16(np.concatenate(parts))


def save_env_setting(path: Path, key: str, value: str) -> bool:
    """Set KEY=value in brain.env, keeping every other line, and keep the file private (600)."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        out: List[str] = []
        found = False
        for line in lines:
            stripped = line.strip()
            if not stripped.startswith("#") and stripped.partition("=")[0].strip().upper() == key:
                if not found:
                    out.append(f"{key}={value}")
                    found = True
                continue
            out.append(line)
        if not found:
            out.append(f"{key}={value}")
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        os.replace(tmp, path)
        return True
    except OSError as e:
        log.warning("Could not save %s in %s: %s", key, path, e)
        return False


class PhoneLink:
    """The connected phone: one WebSocket with an ordered outgoing queue."""

    def __init__(self, ws: web.WebSocketResponse, remote: str) -> None:
        self.ws = ws
        self.remote = remote
        self._out: "asyncio.Queue[Tuple[bool, Any]]" = asyncio.Queue()
        self._sender = asyncio.create_task(self._send_loop())

    def send_json(self, message: Dict[str, Any]) -> None:
        self._out.put_nowait((False, json.dumps(message)))

    def send_audio(self, pcm: bytes) -> None:
        self._out.put_nowait((True, pcm))

    def drop_audio(self) -> None:
        """Barge-in: forget voice that has not been sent yet (messages are kept)."""
        kept: List[Tuple[bool, Any]] = []
        while not self._out.empty():
            item = self._out.get_nowait()
            if not item[0]:
                kept.append(item)
        for item in kept:
            self._out.put_nowait(item)

    async def _send_loop(self) -> None:
        try:
            while True:
                is_audio, data = await self._out.get()
                if self.ws.closed:
                    return
                if is_audio:
                    await self.ws.send_bytes(data)
                else:
                    await self.ws.send_str(data)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # phone gone mid-send
            log.debug("Phone send stopped: %s", e)

    async def close(self, code: int = 1000, message: bytes = b"") -> None:
        self._sender.cancel()
        if not self.ws.closed:
            await self.ws.close(code=code, message=message)


class Brain:
    """Chooses the online or offline brain and routes audio between it, the phone and the robot."""

    def __init__(self, cfg: Config, http: aiohttp.ClientSession, robot: Robot,
                 models: Optional[OfflineModels]) -> None:
        self.cfg = cfg
        self.http = http
        self.robot = robot
        self.models = models
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="offline")
        self.sway = SpeechSway(robot.set_speech_offsets, latency_s=cfg.sway_latency_ms / 1000.0,
                               enabled=cfg.sway)
        self.phone: Optional[PhoneLink] = None
        self.mode = "idle"  # idle | connecting | online | offline
        self.detail = "Waiting for the phone"
        self.last_error = ""
        self.gemini: Optional[GeminiLive] = None
        self.offline: Optional[OfflineConversation] = None
        self._conversation: Optional["asyncio.Task[None]"] = None
        self._models_lock = asyncio.Lock()
        self._greet_done = False
        self._last_activity = 0.0
        self._online_retry_at = 0.0
        self._background: List["asyncio.Task[Any]"] = []
        self.env_path: Optional[Path] = None  # brain.env, where the app's mode choice is saved
        # Added in 0.2: talking on demand, the wake word and the app's buttons.
        self.talking = False  # the phone streams its microphone and the brain answers
        self.estop = False    # emergency stop pressed: no moves until Wake up or Motors on
        self.wake: Optional[WakeWord] = WakeWord(cfg, self._wake_heard_in_thread) if cfg.wake_word else None
        self.awake = True     # with the wake word: False while waiting for "Hey Reachy"
        self._awake_since = 0.0
        self._mute_mic_until = 0.0
        self._speech_until = 0.0  # when the voice already sent to the phone ends playing
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._beep = wake_beep_pcm()
        self._tasks: "set[asyncio.Task[Any]]" = set()

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._background.append(asyncio.create_task(self._status_pusher()))
        if self.wake is not None:
            self._background.append(asyncio.create_task(self._load_wake_word()))
            self._background.append(asyncio.create_task(self._wake_timer()))
        if self.models is not None and self.cfg.offline_preload and self.cfg.brain_mode != "online":
            self._background.append(asyncio.create_task(self.ensure_offline_models()))

    async def shutdown(self) -> None:
        await self._stop_conversation()
        if self.phone is not None:
            await self.phone.close(code=1001, message=b"brain stopping")
            self.phone = None
        if self.wake is not None:
            self.wake.close()
        for task in self._background + list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._background, *self._tasks, return_exceptions=True)
        self.executor.shutdown(wait=False)

    async def ensure_offline_models(self) -> bool:
        if self.models is None:
            return False
        async with self._models_lock:
            if self.models.loaded:
                return True
            loop = asyncio.get_running_loop()
            started = loop.time()
            try:
                await loop.run_in_executor(self.executor, self.models.load)
            except Exception as e:
                self.last_error = self.models.error or str(e)
                log.warning("Offline brain not available: %s", self.last_error)
                return False
            log.info("Offline brain ready (loaded in %.1f s)", loop.time() - started)
            return True

    # ------------------------------------------------------------------ phone

    async def attach(self, phone: PhoneLink, hello: Dict[str, Any]) -> None:
        old = self.phone
        if old is not None:
            log.info("A new phone connected from %s; closing the old link", phone.remote)
            await self._stop_conversation()
            self.talking = False
            await old.close(code=4000, message=b"replaced by a new connection")
        self.phone = phone
        self._greet_done = False
        log.info("Phone connected from %s (%s)", phone.remote, hello.get("app", "unknown app"))
        phone.send_json(self.status_message())
        # Older apps always talk; the 0.2 app can connect just for the buttons ("talk": false).
        if bool(hello.get("talk", True)):
            await self.start_talking(bool(hello.get("greet", True)))
        else:
            self._set_mode("idle", NOT_TALKING)

    async def detach(self, phone: PhoneLink) -> None:
        if phone is not self.phone:
            return
        log.info("Phone disconnected")
        await self._stop_conversation()
        self.talking = False
        self.phone = None
        self._set_mode("idle", "Waiting for the phone")

    async def start_talking(self, greet: bool) -> None:
        """The conversation starts: the phone streams its mic and the brain answers."""
        if self.phone is None or self.talking:
            return
        loop = asyncio.get_running_loop()
        self.talking = True
        self._speech_until = 0.0
        self._awake_since = loop.time()
        self.awake = not self.wake_active()
        if self.wake is not None and self.wake.ready:
            self.wake.reset()
        if self.cfg.wake_on_connect and not self.estop:
            if self.wake_active():
                self._spawn(self._wake_robot_then_rest())
            else:
                self.robot.wake_up()
        self._conversation = asyncio.create_task(self._run_conversation(greet))
        self._to_phone(self.status_message())

    async def stop_talking(self) -> None:
        """The conversation stops, but the phone stays connected for the buttons."""
        if not self.talking:
            return
        self.talking = False
        await self._stop_conversation()
        if self.phone is not None:
            self.phone.drop_audio()
        self._set_mode("idle", NOT_TALKING)

    # ------------------------------------------------------------------ wake word

    def wake_active(self) -> bool:
        return self.wake is not None and self.wake.ready

    async def _load_wake_word(self) -> None:
        assert self.wake is not None
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(self.executor, self.wake.load)
        except Exception as e:
            self.last_error = f"Wake word not available, so the robot listens all the time: {e}"
            log.warning("%s", self.last_error)
            self.error(self.last_error)
            self._to_phone(self.status_message())
            return
        if self.talking:
            self._go_waiting("wake word ready")
        else:
            self.awake = False
            self._to_phone(self.status_message())

    def _wake_heard_in_thread(self, keyword: str) -> None:
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self.listen, "wake word")

    def listen(self, reason: str) -> bool:
        """Start listening: after "Hey Reachy", or when the app's Listen button is pressed."""
        if not self.talking or self.phone is None:
            return False
        now = asyncio.get_running_loop().time()
        self._awake_since = now
        self._last_activity = now
        if self.awake:
            return True  # already listening: the quiet timer simply starts again
        self.awake = True
        log.info("Listening (%s)", reason)
        self._to_phone({"t": "wake", "awake": True, "reason": reason})
        if self.cfg.wake_beep:
            # The beep is a tiny turn of its own, so the app does not time it as an answer.
            self.phone.send_audio(self._beep)
            self._to_phone({"t": "turn_complete"})
            self._mute_mic_until = now + WAKE_MUTE_S
        self._to_phone(self.status_message())
        if self.cfg.wake_antennas and not self.estop:
            self._spawn(self.robot.goto(antennas_deg=ANTENNAS_UP_DEG, duration_s=0.3))
        return True

    def _go_waiting(self, reason: str) -> None:
        """Back to waiting for the wake phrase."""
        if not self.wake_active():
            return
        assert self.wake is not None
        self.awake = False
        self.wake.reset()
        log.info("Waiting for %r (%s)", self.cfg.wake_phrase, reason)
        self._to_phone({"t": "wake", "awake": False, "reason": reason})
        self._to_phone(self.status_message())
        if self.cfg.wake_antennas and self.talking and not self.estop:
            self._spawn(self._rest_antennas())

    async def _rest_antennas(self) -> None:
        await self.robot.wait_until_free(8.0)
        if self.talking and not self.awake and not self.estop:
            rest = abs(float(self.cfg.antenna_rest_deg))
            await self.robot.goto(antennas_deg=(-rest, rest), duration_s=1.0)

    async def _wake_robot_then_rest(self) -> None:
        await self.robot.enable_motors()
        await self.robot.play_wake_up()
        await asyncio.sleep(0.5)
        if self.cfg.wake_antennas:
            await self._rest_antennas()

    async def _wake_timer(self) -> None:
        """Puts the robot back to waiting after WAKE_TIMEOUT_S of quiet."""
        while True:
            await asyncio.sleep(0.5)
            if not (self.talking and self.awake and self.wake_active()):
                continue
            offline = self.offline
            if offline is not None and offline.busy():
                continue
            now = asyncio.get_running_loop().time()
            quiet_since = max(self._last_activity, self._speech_until, self._awake_since)
            if now - quiet_since >= max(3, int(self.cfg.wake_timeout_s)):
                self._go_waiting(f"{int(now - quiet_since)} s of quiet")

    def _spawn(self, coro: Any) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------------ the app's buttons

    async def run_action(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """One button of the app. Answers {"ok": true, "message": ...} or {"ok": false, "error": ...}."""
        robot = self.robot
        try:
            if name == "emergency_stop":
                self.estop = True
                limp = await robot.emergency_stop()
                log.warning("EMERGENCY STOP from the app: servos %s", "limp" if limp else "NOT reached")
                self._to_phone(self.status_message())
                if limp:
                    return _ok("All servos are limp. Press Wake up to use the robot again.")
                return _fail("The robot daemon did not answer. Unplug the servo power now!")
            if name == "listen":
                return _ok("Listening") if self.listen("button") else _fail("Press Start talking first.")
            if name not in ACTIONS:
                return _fail(f"Unknown action {name!r}")
            if not await robot.check_online():
                return _fail("The robot daemon is not reachable on the X5.")
            if name in ("wake_up", "motors_on"):
                self.estop = False
                if name == "wake_up":
                    robot.wake_up()
                else:
                    await robot.enable_motors()
                self._to_phone(self.status_message())
                return _ok("Waking up" if name == "wake_up" else "Motors on")
            if self.estop:
                return _fail(ESTOP_MESSAGE)
            if name == "sleep":
                robot.go_to_sleep()
                return _ok("Going to sleep")
            if name == "stop":
                stopped = await robot.stop_all_moves()
                return _ok(f"Stopped {stopped} move(s)")
            await robot.enable_motors()  # the robot may still be limp, for example after Sleep
            if name == "nod":
                robot.play_move("yes1")
                return _ok("Nodding")
            if name == "play_move":
                move = str(args.get("move", ""))
                if not _MOVE_NAME_RE.match(move):
                    return _fail("That is not a move name.")
                robot.play_move(move)
                return _ok(f"Playing {move}")
            if name in ("play_emotion", "dance"):
                result = robot.execute_tool(name, args)
                return _ok(str(result.get("result", "")))
            if name == "head":
                direction = str(args.get("direction", "")).lower()
                if direction:
                    if direction not in tools.HEAD_DIRECTIONS:
                        return _fail(f"Unknown direction {direction!r}")
                    yaw, pitch = tools.HEAD_DIRECTIONS[direction]
                    roll = 0.0
                else:
                    yaw = _clamp(args.get("yaw"), -45.0, 45.0)
                    pitch = _clamp(args.get("pitch"), -30.0, 30.0)
                    roll = _clamp(args.get("roll"), -20.0, 20.0)
                await robot.goto(head_deg=(yaw, pitch, roll), duration_s=0.8)
                return _ok(f"Head yaw {yaw:.0f}°, pitch {pitch:.0f}°, roll {roll:.0f}°")
            if name == "body":
                yaw = _clamp(args.get("yaw"), -80.0, 80.0)
                await robot.goto(body_deg=yaw, duration_s=1.2)
                return _ok(f"Body turned to {yaw:.0f}°")
            if name == "antennas":
                return await self._antennas(args)
        except Exception:
            log.exception("Action %s failed", name)
            return _fail("The brain hit an error; see its log.")
        return _fail(f"Unknown action {name!r}")

    async def _antennas(self, args: Dict[str, Any]) -> Dict[str, Any]:
        rest = abs(float(self.cfg.antenna_rest_deg))
        pose = str(args.get("pose", "")).lower()
        if pose == "wiggle":
            for right, left in ((-45.0, 45.0), (-5.0, 5.0), (-45.0, 45.0), ANTENNAS_UP_DEG):
                await self.robot.goto(antennas_deg=(right, left), duration_s=0.25)
                await asyncio.sleep(0.32)
            return _ok("Wiggle")
        if pose == "up":
            target = ANTENNAS_UP_DEG
        elif pose == "rest":
            target = (-rest, rest)
        elif pose:
            return _fail(f"Unknown antenna pose {pose!r}")
        else:
            target = (_clamp(args.get("right"), -80.0, 80.0), _clamp(args.get("left"), -80.0, 80.0))
        await self.robot.goto(antennas_deg=target, duration_s=0.6)
        return _ok(f"Antennas right {target[0]:.0f}°, left {target[1]:.0f}°")

    async def list_moves(self) -> Dict[str, Any]:
        moves = await self.robot.list_moves()
        if moves:
            return {"moves": moves, "source": "daemon"}
        return {"moves": sorted(set(tools.CURATED)), "source": "built-in list"}

    async def _answer_action(self, phone: PhoneLink, name: str, args: Dict[str, Any]) -> None:
        result = await self.run_action(name, args)
        phone.send_json({"t": "action", "name": name, **result})

    async def _answer_moves(self, phone: PhoneLink) -> None:
        phone.send_json({"t": "moves", **(await self.list_moves())})

    # ------------------------------------------------------------------ microphone

    def on_mic(self, pcm16: bytes) -> None:
        if not self.talking:
            return
        if not self.awake and self.wake is not None and self.wake.ready:
            self.wake.feed(pcm16)  # waiting for "Hey Reachy": the brains hear nothing
            return
        if self._mute_mic_until and asyncio.get_running_loop().time() < self._mute_mic_until:
            return  # the wake beep
        gemini = self.gemini
        if gemini is not None:
            gemini.feed_audio(pcm16)
            return
        offline = self.offline
        if offline is not None:
            offline.feed_audio(pcm16)

    async def on_phone_event(self, phone: PhoneLink, event: Dict[str, Any]) -> None:
        kind = event.get("t")
        loop = asyncio.get_running_loop()
        if kind == "user":
            if event.get("speaking"):
                self._last_activity = loop.time()
        elif kind == "text":
            text = str(event.get("text", "")).strip()
            if text and self.gemini is not None and self.gemini.ready:
                await self.gemini.send_text(text)
        elif kind == "test_robot":
            if self.estop:
                phone.send_json({"t": "test_robot", "ok": False, "error": ESTOP_MESSAGE})
                return
            ok = await self.robot.test_nod()
            phone.send_json({"t": "test_robot", "ok": ok})
        elif kind == "ping":
            phone.send_json({"t": "pong"})
        elif kind == "set_mode":
            result = await self.set_brain_mode(str(event.get("mode", "")))
            phone.send_json({"t": "set_mode", **result})
        elif kind == "talk":
            if event.get("on", True):
                await self.start_talking(bool(event.get("greet", False)))
            else:
                await self.stop_talking()
            phone.send_json({"t": "talk", "on": self.talking})
        elif kind == "action":
            args = event.get("args")
            # In the background, so a slow move never holds up the microphone audio.
            self._spawn(self._answer_action(phone, str(event.get("name", "")),
                                            args if isinstance(args, dict) else {}))
        elif kind == "list_moves":
            self._spawn(self._answer_moves(phone))

    async def set_brain_mode(self, mode: str) -> Dict[str, Any]:
        """The app chose auto, online or offline: switch now and remember it in brain.env."""
        mode = mode.strip().lower()
        if mode not in BRAIN_MODES:
            return {"ok": False, "error": "mode must be auto, online or offline",
                    "brain_mode": self.cfg.brain_mode}
        if mode == "online" and not self.cfg.gemini_api_key:
            return {"ok": False, "error": "GEMINI_API_KEY is empty in brain.env",
                    "brain_mode": self.cfg.brain_mode}
        saved = save_env_setting(self.env_path, "BRAIN_MODE", mode) if self.env_path else False
        if mode != self.cfg.brain_mode:
            log.info("Brain mode set to %s from the app", mode)
            self.cfg.brain_mode = mode
            self._online_retry_at = 0.0
            if self.phone is not None and self.talking:  # restart the conversation with the new brain
                await self._stop_conversation()
                self._conversation = asyncio.create_task(self._run_conversation(False))
        self._to_phone(self.status_message())
        return {"ok": True, "brain_mode": mode, "saved": saved}

    # ------------------------------------------------------------------ choosing the brain

    async def _run_conversation(self, greet: bool) -> None:
        loop = asyncio.get_running_loop()
        try:
            while self.phone is not None:
                if await self._want_online():
                    self._set_mode("connecting", f"Connecting to {self.cfg.gemini_model}")
                    gemini = GeminiLive(self.cfg, self.http, self, self.handle_tool)
                    self.gemini = gemini
                    try:
                        await gemini.run(greet and not self._greet_done)
                        return  # stopped on purpose
                    except GeminiFailure as failure:
                        self.last_error = failure.reason
                        log.warning("Online brain stopped: %s", failure.reason)
                        self.error(failure.reason)
                        self._online_retry_at = loop.time() + (20.0 if failure.network else 120.0)
                    finally:
                        self.gemini = None
                    if self.cfg.brain_mode == "online":
                        self._set_mode("connecting", "Online failed; trying again in 5 s")
                        await asyncio.sleep(5.0)
                        self._online_retry_at = 0.0
                        continue
                if self.cfg.brain_mode in ("auto", "offline"):
                    if await self.ensure_offline_models():
                        await self._run_offline(greet and not self._greet_done)
                        continue
                    self._set_mode("idle", "No brain available")
                    self.error(self.last_error or "The offline brain is not installed.")
                    await asyncio.sleep(15.0)
                    continue
                self._set_mode("idle", "Online only, and online is not available")
                await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("The conversation loop crashed")
            self.error("The brain hit an unexpected error. Press Stop, then Start.")

    async def _want_online(self) -> bool:
        if self.cfg.brain_mode == "offline":
            return False
        if not self.cfg.gemini_api_key:
            if self.cfg.brain_mode == "online":
                self.last_error = "GEMINI_API_KEY is empty in brain.env"
            return False
        if self.cfg.brain_mode == "online":
            return True
        if asyncio.get_running_loop().time() < self._online_retry_at:
            return False
        return await self._internet_ok()

    async def _internet_ok(self) -> bool:
        host, port = self.cfg.net_check_host, 443
        if self.cfg.gemini_ws_url:  # testing against a local server
            parsed = urlparse(self.cfg.gemini_ws_url)
            host = parsed.hostname or host
            port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=3.0)
        except (OSError, asyncio.TimeoutError):
            return False
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
        return True

    async def _run_offline(self, greet: bool) -> None:
        assert self.models is not None
        loop = asyncio.get_running_loop()
        conversation = OfflineConversation(self.cfg, self.models, self.http, self,
                                           self._run_tool, self.executor)
        self.offline = conversation
        reason = "no internet" if self.cfg.brain_mode == "auto" and self.cfg.gemini_api_key else "offline mode"
        self._set_mode("offline", f"Offline brain ({reason})")
        try:
            if greet:
                self._greet_done = True
                conversation.say(tools.OFFLINE_GREETING)
            while self.phone is not None:
                await asyncio.sleep(max(5.0, float(self.cfg.net_check_seconds)))
                if self.cfg.brain_mode != "auto" or not self.cfg.gemini_api_key:
                    continue
                if loop.time() < self._online_retry_at or loop.time() - self._last_activity < 5.0:
                    continue  # waiting for the retry time, or in the middle of a conversation
                if await self._internet_ok():
                    log.info("Internet is back: switching to the online brain")
                    return
        finally:
            self.offline = None
            await conversation.close()

    async def _stop_conversation(self) -> None:
        task, self._conversation = self._conversation, None
        gemini = self.gemini
        if gemini is not None:
            await gemini.stop()
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.sway.reset()

    # ------------------------------------------------------------------ events from the brains

    def online_ready(self, model: str) -> None:
        self._greet_done = True
        self.last_error = ""
        self._set_mode("online", f"Online: {model}")

    def bot_audio(self, pcm: bytes) -> None:
        phone = self.phone
        if phone is None:
            return
        phone.send_audio(pcm)
        self.sway.feed(pcm)
        now = asyncio.get_running_loop().time()
        self._last_activity = now
        self._speech_until = max(now, self._speech_until) + len(pcm) / (2.0 * PHONE_OUT_RATE)

    def user_text(self, text: str) -> None:
        self._last_activity = asyncio.get_running_loop().time()
        self._to_phone({"t": "user_text", "text": text})

    def bot_text(self, text: str) -> None:
        self._to_phone({"t": "bot_text", "text": text})

    def interrupted(self) -> None:
        self._speech_until = 0.0
        if self.phone is not None:
            self.phone.drop_audio()
        self._to_phone({"t": "interrupted"})
        self.sway.reset()

    def turn_complete(self) -> None:
        self._to_phone({"t": "turn_complete"})
        self.sway.finish()

    def error(self, message: str) -> None:
        self._to_phone({"t": "error", "message": message})

    # ------------------------------------------------------------------ tools

    def handle_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Online tool calls (the offline brain uses the same path through _run_tool)."""
        if name == "volume_control":
            try:
                percent = int(float(args.get("volume", 70)))
            except (TypeError, ValueError):
                percent = 70
            percent = max(0, min(100, percent))
            self._to_phone({"t": "volume", "percent": percent})
            result: Dict[str, Any] = {"result": f"volume set to {percent}%"}
        else:
            result = self.robot.execute_tool(name, args)
        if name != "idle_do_nothing":
            self._to_phone({"t": "tool", "name": name, "args": args})
        return result

    def _run_tool(self, name: str, args: Dict[str, Any]) -> None:
        self.handle_tool(name, args)

    # ------------------------------------------------------------------ status

    def status_message(self) -> Dict[str, Any]:
        offline_ready = bool(self.models is not None and self.models.loaded)
        return {
            "t": "status",
            "brain": self.mode,
            "brain_mode": self.cfg.brain_mode,
            "detail": self.detail,
            "online_model": self.cfg.gemini_model,
            "offline_ready": offline_ready,
            "robot": self.robot.online,
            "error": self.last_error,
            "version": __version__,
            "talking": self.talking,
            "awake": self.awake,
            "wake_word": self.cfg.wake_phrase if self.wake_active() else "",
            "estop": self.estop,
        }

    def _set_mode(self, mode: str, detail: str) -> None:
        if mode != self.mode or detail != self.detail:
            log.info("Brain: %s (%s)", mode, detail)
        self.mode = mode
        self.detail = detail
        self._to_phone(self.status_message())

    def _to_phone(self, message: Dict[str, Any]) -> None:
        phone = self.phone
        if phone is not None:
            phone.send_json(message)

    async def _status_pusher(self) -> None:
        last_robot: Optional[bool] = None
        while True:
            await asyncio.sleep(5.0)
            if self.phone is not None and self.robot.online != last_robot:
                last_robot = self.robot.online
                self._to_phone(self.status_message())


def create_app(brain: Brain, cfg: Config) -> web.Application:
    def authorized(request: web.Request) -> bool:
        token = cfg.phone_token
        if not token:
            return True
        supplied = request.headers.get("Authorization", "")
        supplied = supplied[7:] if supplied.startswith("Bearer ") else request.query.get("token", "")
        return hmac.compare_digest(supplied.encode("utf-8"), token.encode("utf-8"))

    async def index(request: web.Request) -> web.Response:
        return web.Response(text=f"Reachy X5 brain {__version__} is running. Brain: {brain.mode}.\n")

    async def status(request: web.Request) -> web.Response:
        if not authorized(request):
            return web.json_response({"error": "wrong or missing token"}, status=401)
        return web.json_response(brain.status_message())

    async def test_robot(request: web.Request) -> web.Response:
        if not authorized(request):
            return web.json_response({"error": "wrong or missing token"}, status=401)
        if brain.estop:
            return web.json_response({"ok": False, "error": ESTOP_MESSAGE}, status=409)
        ok = await brain.robot.test_nod()
        return web.json_response({"ok": ok, "robot": brain.robot.online, "daemon": cfg.daemon_url})

    async def get_mode(request: web.Request) -> web.Response:
        if not authorized(request):
            return web.json_response({"error": "wrong or missing token"}, status=401)
        return web.json_response({"brain_mode": cfg.brain_mode, "brain": brain.mode})

    async def post_mode(request: web.Request) -> web.Response:
        if not authorized(request):
            return web.json_response({"error": "wrong or missing token"}, status=401)
        mode = request.query.get("mode", "")
        if not mode and request.can_read_body:
            try:
                body = await request.json()
                mode = str(body.get("mode", "")) if isinstance(body, dict) else ""
            except ValueError:
                mode = ""
        result = await brain.set_brain_mode(mode)
        return web.json_response(result, status=200 if result.get("ok") else 400)

    async def action(request: web.Request) -> web.Response:
        if not authorized(request):
            return web.json_response({"error": "wrong or missing token"}, status=401)
        body: Dict[str, Any] = {}
        if request.can_read_body:
            try:
                data = await request.json()
                body = data if isinstance(data, dict) else {}
            except ValueError:
                body = {}
        args = body.get("args") if isinstance(body.get("args"), dict) else {}
        args = {**{k: v for k, v in request.query.items() if k not in ("name", "token")}, **args}
        name = str(body.get("name") or request.query.get("name", ""))
        result = await brain.run_action(name, args)
        return web.json_response(result, status=200 if result.get("ok") else 400)

    async def moves(request: web.Request) -> web.Response:
        if not authorized(request):
            return web.json_response({"error": "wrong or missing token"}, status=401)
        return web.json_response(await brain.list_moves())

    async def phone(request: web.Request) -> web.StreamResponse:
        if not authorized(request):
            return web.Response(status=401, text="wrong or missing token")
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)
        link = PhoneLink(ws, request.remote or "?")
        attached = False
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.BINARY:
                    if not attached:
                        attached = True
                        await brain.attach(link, {})
                    brain.on_mic(msg.data)
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    try:
                        event = json.loads(msg.data)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    if not attached:
                        attached = True
                        await brain.attach(link, event if event.get("t") == "hello" else {})
                        if event.get("t") == "hello":
                            continue
                    if link is brain.phone:
                        await brain.on_phone_event(link, event)
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    break
        finally:
            if attached:
                await brain.detach(link)
            await link.close()
        return ws

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/status", status)
    app.router.add_post("/test_robot", test_robot)
    app.router.add_get("/phone", phone)
    app.router.add_get("/mode", get_mode)
    app.router.add_post("/mode", post_mode)
    app.router.add_post("/action", action)
    app.router.add_get("/moves", moves)
    return app
