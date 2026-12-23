"""Brain 0.5 tests: talking to the robot always moves its servos.

A stand-in for Pollen's daemon keeps its state (servo board found or not, motors on or off, a move
playing) and records everything the brain sends, over REST and over the live link (/ws/sdk)."""

import asyncio
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import aiohttp
import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

from reachy_brain.alive import AliveMotion  # noqa: E402
from reachy_brain.app import ESTOP_MESSAGE, Brain, create_app  # noqa: E402
from reachy_brain.config import Config, load_config  # noqa: E402
from reachy_brain.robot import Robot, daemon_problem  # noqa: E402

from test_groq import KEY, SEGMENT, FakeModels, FakePhone, sse, wait_for  # noqa: E402

DEG = math.degrees


class FakeDaemon:
    def __init__(self) -> None:
        self.state, self.error, self.motors = "running", None, "disabled"
        self.reply = "[happy] I am fine, thank you for asking."
        self.calls: List[str] = []            # REST calls that change something, in order
        self.bodies: List[Any] = []
        self.live: List[Dict[str, Any]] = []  # what came over the live link
        self.moving_until = 0.0
        self.refused = 0
        self.joints = {"body": 0.0, "antennas": [-0.17, 0.17]}
        self.enable_delay = 0.0
        self.sockets: List[web.WebSocketResponse] = []
        self.port = 0

    def fail(self, error="[Errno 121] Remote I/O error"):
        self.state, self.error, self.motors = "error", error, "disabled"

    def restart(self):
        self.state, self.error, self.motors = "running", None, "disabled"

    def status_json(self):
        backend = {"motor_control_mode": self.motors, "error": None} if self.state == "running" else None
        return {"type": "daemon_status", "state": self.state, "error": self.error, "backend_status": backend}

    async def rest(self, request):
        path = request.path
        if path == "/api/daemon/status":
            return web.json_response(self.status_json())
        if self.state != "running":
            return web.json_response({"detail": "Backend not running"}, status=503)
        if path == "/api/move/running":
            return web.json_response([{"uuid": "m"}] if time.monotonic() < self.moving_until else [])
        body = await request.json() if request.can_read_body else None
        if path.startswith("/api/motors/set_mode/"):
            mode = path.rsplit("/", 1)[1]
            if mode == "enabled" and self.enable_delay:
                await asyncio.sleep(self.enable_delay)
            self.motors = mode
            self.calls.append(mode)
        elif path.startswith("/api/move/") and path != "/api/move/stop":
            if time.monotonic() < self.moving_until:
                self.refused += 1
                return web.json_response({"detail": "busy"}, status=409)
            self.calls.append(path.replace("/api/move/", ""))
            self.moving_until = time.monotonic() + (body or {}).get("duration", 0.4)
            if body and body.get("antennas"):
                self.joints["antennas"] = body["antennas"]
            if body and body.get("body_yaw") is not None:
                self.joints["body"] = body["body_yaw"]
        self.bodies.append(body)
        return web.json_response({"uuid": f"u{len(self.calls)}"})

    async def sdk(self, request):
        if self.state != "running":
            return web.Response(status=403)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.append(ws)

        async def push():
            n = 0
            while not ws.closed:
                await ws.send_str(json.dumps({"type": "joint_positions",
                                              "head_joint_positions": [self.joints["body"]] + [0.0] * 6,
                                              "antennas_joint_positions": self.joints["antennas"]}))
                if n % 25 == 0:
                    await ws.send_str(json.dumps(self.status_json()))
                n += 1
                await asyncio.sleep(0.02)
        pusher = asyncio.create_task(push())
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                data = json.loads(msg.data)
                data["moving"] = time.monotonic() < self.moving_until
                data["at"] = time.monotonic()
                self.live.append(data)
                if data["type"] == "set_full_target" and not data["moving"]:
                    self.joints["antennas"] = data.get("antennas", self.joints["antennas"])
                    self.joints["body"] = data.get("body_yaw", self.joints["body"])
        pusher.cancel()
        return ws

    async def llm(self, request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(sse([{"choices": [{"delta": {"content": self.reply}}]}]))
        await resp.write_eof()
        return resp

    async def start(self):
        app = web.Application()
        app.router.add_post("/openai/v1/chat/completions", self.llm)
        app.router.add_get("/ws/sdk", self.sdk)
        app.router.add_route("*", "/api/{tail:.*}", self.rest)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    async def stop(self):
        for ws in self.sockets:
            await ws.close()
        await self.runner.cleanup()

    def targets(self, key):
        return [m[key] for m in self.live if m["type"] == "set_full_target" and key in m]


class Rig:
    """A brain with a phone in a conversation, against the stand-in daemon."""

    async def __aenter__(self):
        self.daemon = FakeDaemon()
        await self.daemon.start()
        return self

    async def talk(self, env_path=None, **settings):
        url = f"http://127.0.0.1:{self.daemon.port}"
        self.cfg = Config(groq_api_key=KEY, groq_url=url + "/openai/v1", daemon_url=url, llm_url=url)
        for key, value in settings.items():
            setattr(self.cfg, key, value)
        self.http = aiohttp.ClientSession()
        self.robot = Robot(url, self.http)
        self.brain = Brain(self.cfg, self.http, self.robot, FakeModels())
        self.brain.env_path = env_path
        self.brain.start()
        await self.robot.start()
        await asyncio.sleep(0.15)
        self.phone = FakePhone()
        self.brain.phone = self.phone
        await self.brain.start_talking(greet=False)
        assert await wait_for(lambda: self.brain.offline is not None)
        return self

    def errors(self):
        return [m["message"] for m in self.phone.messages if m.get("t") == "error"]

    async def __aexit__(self, *exc):
        self.brain.phone = None
        await self.brain._stop_conversation()
        await self.brain.shutdown()
        await self.robot.stop()
        await self.http.close()
        await self.daemon.stop()


# ---------------------------------------------------------------------- talking switches the servos on

async def test_the_robot_wakes_when_the_conversation_starts():
    async with Rig() as rig:
        await rig.talk()
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls)
        assert rig.daemon.calls[:2] == ["enabled", "play/wake_up"] and rig.robot.motors == "enabled"


async def test_talking_wakes_a_limp_robot():
    """The fault of 23 December: the daemon restarted while the app was already connected."""
    async with Rig() as rig:
        await rig.talk(wake_on_connect=False)
        await asyncio.sleep(0.4)
        assert rig.daemon.calls == [] and rig.robot.motors == "disabled"
        rig.brain.hearing(True)
        assert await wait_for(lambda: rig.daemon.calls[:2] == ["enabled", "play/wake_up"])
        assert await wait_for(lambda: not rig.brain._waking)
        assert rig.brain.status_message()["motors"] == "enabled"
        n = len(rig.daemon.calls)
        rig.brain.hearing(False)
        rig.brain.hearing(True)                       # already awake: it is not woken again
        await asyncio.sleep(0.3)
        assert "play/wake_up" not in rig.daemon.calls[n:]


async def test_it_can_be_switched_off():
    async with Rig() as rig:
        await rig.talk(wake_on_connect=False, wake_on_talk=False)
        rig.brain.hearing(True)
        rig.brain.user_text("hello")
        await asyncio.sleep(0.4)
        assert rig.daemon.calls == []


async def test_the_daemon_comes_back_during_a_conversation():
    async with Rig() as rig:
        rig.daemon.fail()
        await rig.talk()
        await asyncio.sleep(0.3)
        assert not rig.robot.online and rig.daemon.calls == []
        rig.daemon.restart()
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls, 6)   # nobody pressed anything
        assert await wait_for(lambda: len(rig.daemon.targets("antennas")) > 5, 6)  # and it moves again


async def test_never_after_the_emergency_stop():
    async with Rig() as rig:
        await rig.talk()
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls)
        assert (await rig.brain.run_action("emergency_stop", {}))["ok"]
        n = len(rig.daemon.calls)
        rig.brain.hearing(True)
        rig.brain.user_text("dance please")
        rig.brain._run_tool("dance", {})
        rig.brain._run_tool("ai_dance", {})
        await rig.brain.offline._reply_to(SEGMENT)
        await asyncio.sleep(0.8)
        assert rig.daemon.calls[n:] == [] and rig.daemon.motors == "disabled"
        live = len(rig.daemon.live)
        await asyncio.sleep(0.4)
        assert len(rig.daemon.live) == live           # the live movement is silent too
        assert (await rig.brain.run_action("wake_up", {}))["ok"]
        assert await wait_for(lambda: rig.daemon.motors == "enabled")


async def test_emergency_stop_wins_over_a_wake_up_on_its_way():
    async with Rig() as rig:
        await rig.talk(wake_on_connect=False)
        rig.daemon.enable_delay = 0.4                 # the servos are just being switched on ...
        rig.brain.hearing(True)
        await asyncio.sleep(0.1)
        await rig.brain.run_action("emergency_stop", {})   # ... when the red button is pressed
        await asyncio.sleep(1.0)
        assert rig.daemon.motors == "disabled" and "play/wake_up" not in rig.daemon.calls


async def test_a_sleeping_robot_ignores_noise_but_wakes_for_a_sentence():
    async with Rig() as rig:
        await rig.talk()
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls and not rig.brain._waking)
        await rig.brain.run_action("sleep", {})
        assert await wait_for(lambda: "play/goto_sleep" in rig.daemon.calls)
        rig.daemon.motors = "disabled"                # Pollen's sleep move ends with the motors off
        await rig.robot.check_online()
        rig.robot._motors_set_at = -10.0
        await rig.robot.check_online()
        n = len(rig.daemon.calls)
        rig.brain.hearing(True)
        await asyncio.sleep(0.3)
        assert rig.daemon.calls[n:] == []             # a noise: it keeps sleeping
        rig.brain.user_text("good morning")
        assert await wait_for(lambda: rig.daemon.calls[n:][:2] == ["enabled", "play/wake_up"])


async def test_a_spoken_command_waits_until_the_robot_is_up():
    async with Rig() as rig:
        await rig.talk(wake_on_connect=False)
        rig.brain.user_text("look left")
        rig.brain._run_tool("move_head", {"direction": "left"})
        assert await wait_for(lambda: "goto" in rig.daemon.calls, 6)
        assert rig.daemon.calls[:3] == ["enabled", "play/wake_up", "goto"] and rig.daemon.refused == 0


# ---------------------------------------------------------------------- honest about the servo board

async def test_a_missing_servo_board_is_reported():
    async with Rig() as rig:
        rig.daemon.fail()
        await rig.talk()
        assert await wait_for(lambda: any("servo board" in e for e in rig.errors()), 4)
        assert sum("servo board" in e for e in rig.errors()) == 1    # once, not every second
        status = rig.brain.status_message()
        assert status["robot"] is False and "servo board" in status["robot_error"]
        for action in ("wake_up", "nod"):
            answer = await rig.brain.run_action(action, {})
            assert not answer["ok"] and "servo board" in answer["error"]
        assert "servo board" in (await rig.brain.test_robot())["error"]
        assert "Nothing moved" in rig.robot.execute_tool("dance", {})["result"]


def test_daemon_problem_words():
    assert daemon_problem("running", "") == ""
    assert "servo board" in daemon_problem("error", "[Errno 121] Remote I/O error")
    assert "starting" in daemon_problem("starting", "")
    assert "disk full" in daemon_problem("error", "disk full")


async def test_http_status_and_test_robot(aiohttp_unused=None):
    async with Rig() as rig:
        await rig.talk()
        app_runner = web.AppRunner(create_app(rig.brain, rig.cfg))
        await app_runner.setup()
        site = web.TCPSite(app_runner, "127.0.0.1", 0)
        await site.start()
        url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        try:
            async with rig.http.get(url + "/status") as r:
                status = await r.json()
            assert status["robot"] is True and status["robot_error"] == "" and status["motors"] == "enabled"
            rig.daemon.fail()
            async with rig.http.post(url + "/test_robot") as r:
                answer = await r.json()
            assert answer["ok"] is False and "servo board" in answer["error"] and answer["robot"] is False
            rig.brain.estop = True
            async with rig.http.post(url + "/test_robot") as r:
                assert r.status == 409 and (await r.json())["error"] == ESTOP_MESSAGE
        finally:
            await app_runner.cleanup()


async def test_the_emergency_stop_survives_a_restart_of_the_brain(tmp_path):
    env, latch = tmp_path / "brain.env", tmp_path / ".emergency_stop"
    env.write_text("PHONE_TOKEN=x\n")
    async with Rig() as rig:
        await rig.talk(env_path=env)
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls and not rig.brain._waking)
        assert (await rig.brain.run_action("emergency_stop", {}))["ok"] and latch.exists()
    async with Rig() as rig:                          # the service restarted, the app connected again
        await rig.talk(env_path=env)
        assert rig.brain.status_message()["estop"] is True
        rig.brain.hearing(True)
        await asyncio.sleep(0.6)
        assert rig.daemon.calls == [] and rig.daemon.motors == "disabled"
        assert (await rig.brain.run_action("wake_up", {}))["ok"] and not latch.exists()
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls)
    latch.write_text("another start of the board\n")
    async with Rig() as rig:                          # switched off and on: it wakes as usual
        await rig.talk(env_path=env)
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls)


# ---------------------------------------------------------------------- what moves

async def test_head_antennas_and_body_all_move_while_you_talk_and_it_answers():
    async with Rig() as rig:
        await rig.talk()
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls and not rig.brain._waking)
        await asyncio.sleep(1.2)
        rig.daemon.live.clear()
        before = rig.daemon.joints["antennas"][0]
        rig.brain.hearing(True)
        await asyncio.sleep(1.0)
        heads = [m["offsets"] for m in rig.daemon.live if m["type"] == "set_speech_offsets"]
        antennas, bodies = rig.daemon.targets("antennas"), rig.daemon.targets("body_yaw")
        assert max(abs(DEG(h[3])) for h in heads) > 5                              # the head tilts
        assert DEG(max(a[0] for a in antennas) - before) > 20                       # the antennas spring up
        assert max(abs(DEG(b)) for b in bodies) > 3                                # the body turns a little
        rig.brain.thinking()
        await asyncio.sleep(0.8)
        rig.daemon.live.clear()
        rig.brain.alive.speaking_until(asyncio.get_running_loop().time() + 5)
        for i in range(60):                                                        # it talks for 3 s
            wobble = math.sin(i * 0.9)
            rig.brain.alive.set_sway((0.0, 0.0, 0.0, 0.03 * wobble, 0.07 * wobble, 0.12 * wobble))
            await asyncio.sleep(0.05)
        antennas, bodies = rig.daemon.targets("antennas"), rig.daemon.targets("body_yaw")
        assert DEG(max(a[1] for a in antennas) - min(a[1] for a in antennas)) > 10
        assert DEG(max(bodies) - min(bodies)) > 5


async def test_live_movement_pauses_while_a_move_plays():
    async with Rig() as rig:
        await rig.talk()
        assert await wait_for(lambda: "play/wake_up" in rig.daemon.calls and not rig.brain._waking)
        await asyncio.sleep(1.0)
        assert await wait_for(lambda: len(rig.daemon.targets("antennas")) > 3, 4)
        rig.daemon.live.clear()
        await rig.robot.goto(body_deg=40.0, antennas_deg=(-60.0, 60.0), duration_s=1.5)
        await asyncio.sleep(1.4)
        during = [m for m in rig.daemon.live if m["type"] == "set_full_target" and m["moving"]]
        assert len(during) <= 2                       # the daemon drives them during the move
        await asyncio.sleep(1.5)
        after = [m["body_yaw"] for m in rig.daemon.live if m["type"] == "set_full_target" and "body_yaw" in m]
        assert after and abs(DEG(after[0]) - 40.0) < 3          # it goes on from where the move ended
        assert abs(DEG(after[-1]) - 40.0) < 15                  # and keeps facing where you sent it


# ---------------------------------------------------------------------- the engine by itself

def steps(alive, t, seconds):
    out = []
    for _ in range(int(round(seconds / 0.04))):
        out.append(alive.step(t, 0.04))
        t += 0.04
    return out, t


def test_antennas_react_within_a_quarter_of_a_second():
    alive = AliveMotion(lambda live: None, lambda: True, base=lambda: ((-0.1745, 0.1745), 0.0))
    _, t = steps(alive, 50.0, 40.0)                    # calm: nobody has talked for a while
    before = alive._antennas[:]
    alive.set_state("listening")
    out, t = steps(alive, t, 0.25)
    assert DEG(out[-1].antennas[0] - before[0]) > 20 and DEG(before[1] - out[-1].antennas[1]) > 20
    out, t = steps(alive, t, 20.0)                     # never far past straight up: they must not meet
    assert max(DEG(o.antennas[0]) for o in out) < 12.1 and min(DEG(o.antennas[1]) for o in out) > -12.1


def test_servos_rest_after_a_long_silence():
    alive = AliveMotion(lambda live: None, lambda: True, base=lambda: ((-0.1745, 0.1745), 0.0))
    alive.set_state("listening")
    _, t = steps(alive, 10.0, 1.0)
    alive.set_state("idle")
    busy, t = steps(alive, t, 10.0)
    _, t = steps(alive, t, 60.0)
    calm, t = steps(alive, t, 10.0)

    def travel(out):
        return sum(abs(b.antennas[0] - a.antennas[0]) for a, b in zip(out, out[1:]))
    assert travel(calm) < 0.35 * travel(busy)


def test_it_takes_over_from_where_the_robot_is():
    free = {"on": False}
    alive = AliveMotion(lambda live: None, lambda: True, free=lambda: free["on"],
                        present=lambda: ((-1.0, 1.0), 0.6), base=lambda: ((-0.17, 0.17), 0.0))
    out, t = steps(alive, 5.0, 0.4)
    assert all(o.antennas is None and o.body is None for o in out)
    free["on"] = True
    out, t = steps(alive, t, 3.0)
    assert abs(out[0].body - 0.6) < math.radians(3) and abs(out[0].antennas[0] + 1.0) < 0.45
    fastest = max(abs(b.body - a.body) for a, b in zip(out, out[1:])) / 0.04
    assert DEG(fastest) <= 46 and abs(out[-1].body) < 0.1      # it turns back gently


def test_settings(tmp_path):
    env = tmp_path / "brain.env"
    env.write_text("ALIVE_SIZE=9\nWAKE_ON_TALK=off\n")
    cfg = load_config(env)
    assert cfg.alive_size == 1.5 and cfg.wake_on_talk is False
    env.write_text("ALIVE_SIZE=0.7\n")
    cfg = load_config(env)
    assert cfg.alive_size == 0.7 and cfg.wake_on_talk is True


async def test_wake_word_robot_rests_until_it_hears_its_name():
    alive = AliveMotion(lambda live: None, lambda: True, base=lambda: ((-0.6, 0.6), 0.0), resting=lambda: True)
    out, _ = steps(alive, 5.0, 20.0)
    assert max(abs(o.antennas[0] + 0.6) for o in out) < 1e-6 and max(abs(o.body) for o in out) < 1e-6


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
