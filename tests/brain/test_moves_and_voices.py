"""Brain 0.4 tests: the AI moves the robot, live movement, voice styles. Run on a PC with a fake
Groq API, a fake llama-server and a fake Reachy Mini daemon (REST + /ws/sdk)."""

import asyncio
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import aiohttp
import numpy as np
import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

from reachy_brain import tools, voices  # noqa: E402
from reachy_brain.alive import MAX_PITCH, MAX_ROLL, MAX_YAW, AliveMotion, Live  # noqa: E402
from reachy_brain.app import Brain, create_app  # noqa: E402
from reachy_brain.config import Config, load_config  # noqa: E402
from reachy_brain.offline import sentence_cut  # noqa: E402
from reachy_brain.robot import Robot  # noqa: E402
from reachy_brain.sway import ZERO  # noqa: E402

from test_groq import FakeModels, FakePhone, KEY, SEGMENT, sse, wait_for  # noqa: E402


class FakeWorld:
    """Groq, llama-server and the robot daemon on one local port."""

    def __init__(self, groq_text: str):
        self.groq_text = groq_text
        self.requests: List[tuple] = []          # (method, path, body)
        self.offsets: List[List[float]] = []
        self.running: List[dict] = []
        self.runner = None
        self.port = 0

    async def groq(self, request):
        await request.json()
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(sse([{"choices": [{"delta": {"content": self.groq_text}}]}]))
        await resp.write_eof()
        return resp

    async def local(self, request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(sse([{"choices": [{"delta": {"content": "[happy] Local."}}]}]))
        await resp.write_eof()
        return resp

    async def daemon(self, request):
        body = None
        if request.can_read_body:
            try:
                body = await request.json()
            except ValueError:
                body = None
        self.requests.append((request.method, request.path, body))
        if request.path == "/api/move/running":
            return web.json_response(self.running)
        if request.path.startswith("/api/move/"):
            return web.json_response({"uuid": f"u{len(self.requests)}"})
        return web.json_response({"ok": True})

    async def sdk(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                data = json.loads(msg.data)
                if data.get("type") == "set_speech_offsets":
                    self.offsets.append(data["offsets"])
        return ws

    async def start(self):
        app = web.Application()
        app.router.add_post("/openai/v1/chat/completions", self.groq)
        app.router.add_post("/v1/chat/completions", self.local)
        app.router.add_get("/ws/sdk", self.sdk)
        app.router.add_route("*", "/api/{tail:.*}", self.daemon)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    async def stop(self):
        await self.runner.cleanup()

    def moves(self) -> List[tuple]:
        return [(m, p, b) for m, p, b in self.requests
                if p.startswith("/api/move/") and p != "/api/move/running"]


def cfg_for(port: int, **kw) -> Config:
    cfg = Config(groq_api_key=KEY, groq_url=f"http://127.0.0.1:{port}/openai/v1",
                 llm_url=f"http://127.0.0.1:{port}", daemon_url=f"http://127.0.0.1:{port}")
    for k, v in kw.items():
        setattr(cfg, k, v)
    return cfg


async def start_brain(world: FakeWorld, http, **kw):
    cfg = cfg_for(world.port, **kw)
    robot = Robot(cfg.daemon_url, http)
    await robot.start()
    brain = Brain(cfg, http, robot, FakeModels())
    brain.start()
    phone = FakePhone()
    brain.phone = phone
    brain.talking = True
    await robot.check_online()
    task = asyncio.create_task(brain._run_conversation(greet=False))
    assert await wait_for(lambda: brain.offline is not None)
    return brain, robot, phone, task


async def stop_brain(brain, robot, task):
    brain.phone = None
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await brain.shutdown()
    await robot.stop()


@pytest.fixture
async def http():
    session = aiohttp.ClientSession()
    yield session
    await session.close()


# ---------------------------------------------------------------------- the AI moves the robot

def test_action_tags_parse():
    assert tools.action_tags("Sure! [look:left] then [turn: right] [nod] [antennas:wiggle]") == [
        ("look", {"direction": "left"}), ("turn", {"direction": "right"}), ("nod", {})]
    assert tools.action_tags("[sad] oh no [emotion:loving]") == [
        ("emotion", {"emotion": "sad"}), ("emotion", {"emotion": "loving"})]
    assert tools.action_tags("[fly] [look:sideways] plain text") == []
    assert tools.strip_tags("Watch this! [dance] [look: left]") == "Watch this!"


def test_never_cut_inside_a_tag():
    text = "[happy] Okay, [look: left, then] fine. More"
    cut = sentence_cut(text, first=True)
    assert "[" not in text[:cut] or "]" in text[:cut]
    long = "word " * 30 + "[look: left] " + "word " * 10
    cut = sentence_cut(long)
    assert text.count("[") == text.count("]")
    piece = long[:cut]
    assert piece.count("[") == piece.count("]")


async def test_ai_moves_run_in_order_on_the_robot(http):
    world = FakeWorld("[excited] Sure, watch this! [look:left] [dance] And now [turn:right] done.")
    await world.start()
    brain, robot, phone, task = await start_brain(world, http)
    try:
        await brain.offline._reply_to(SEGMENT)
        assert await wait_for(lambda: len([1 for m in world.moves() if "body_yaw" in (m[2] or {})]) >= 1, 8)
        moves = world.moves()
        paths = [p for _, p, _ in moves]
        # the leading emotion first, then look left, then a dance, then the body turn
        assert any("/recorded-move-dataset/" in p for p in paths)
        head = [b for _, p, b in moves if p == "/api/move/goto" and b and "head_pose" in b]
        assert head and math.isclose(math.degrees(head[0]["head_pose"]["yaw"]), 40.0, abs_tol=0.01)
        turn = [b for _, p, b in moves if p == "/api/move/goto" and b and "body_yaw" in b]
        assert math.isclose(math.degrees(turn[0]["body_yaw"]), -45.0, abs_tol=0.01)
        i_head = next(i for i, (_, p, b) in enumerate(moves) if b and "head_pose" in b)
        i_turn = next(i for i, (_, p, b) in enumerate(moves) if b and "body_yaw" in b)
        assert i_head < i_turn
        spoken = " ".join(m["text"] for m in phone.messages if m.get("t") == "bot_text")
        assert "[" not in spoken and "look" not in spoken and "Sure," in spoken
        assert any(m.get("t") == "tool" and m.get("name") == "look" for m in phone.messages)
    finally:
        await stop_brain(brain, robot, task)
        await world.stop()


async def test_no_ai_moves_after_emergency_stop_or_when_off(http):
    world = FakeWorld("[happy] Okay! [look:left] [dance]")
    await world.start()
    brain, robot, phone, task = await start_brain(world, http)
    try:
        await brain.run_action("emergency_stop", {})
        before = len(world.moves())
        await brain.offline._reply_to(SEGMENT)
        await asyncio.sleep(0.5)
        goto_after = [m for m in world.moves()[before:] if m[1] == "/api/move/goto"]
        assert goto_after == []
        brain.estop = False
        brain.cfg.ai_moves = False
        before = len(world.moves())
        brain.offline._speaking_until = 0.0
        await brain.offline._reply_to(SEGMENT)
        await asyncio.sleep(0.5)
        assert [m for m in world.moves()[before:] if m[1] == "/api/move/goto" and "head_pose" in (m[2] or {})] == []
    finally:
        await stop_brain(brain, robot, task)
        await world.stop()


# ---------------------------------------------------------------------- live movement

def run(alive, t, seconds):
    """Steps the engine; returns the last output and the new time."""
    out = None
    for _ in range(int(seconds / 0.04)):
        out = alive.step(t, 0.04)
        t += 0.04
    return out, t


def test_alive_states_and_limits():
    allowed = {"on": True}
    alive = AliveMotion(lambda live: None, lambda: allowed["on"], scale=lambda: 1.5)
    t = 100.0
    for state in ("idle", "listening", "thinking", "speaking"):
        alive.set_state(state)
        if state == "speaking":
            alive.speaking_until(t + 50)
        for _ in range(200):
            out = alive.step(t, 0.04)
            t += 0.04
            x, y, z, roll, pitch, yaw = out.offsets
            assert abs(roll) <= MAX_ROLL + 1e-9 and abs(pitch) <= MAX_PITCH + 1e-9 and abs(yaw) <= MAX_YAW + 1e-9
            assert max(abs(x), abs(y), abs(z)) <= 0.007 + 1e-9
            assert max(abs(v) for v in out.antennas) <= math.radians(70) + 1e-9
            assert abs(out.body) <= math.radians(14) + 1e-9
    # thinking looks up and to one side, listening tilts the head
    alive.set_state("thinking")
    out, t = run(alive, t, 2.0)
    assert out.offsets[4] < 0 and abs(out.offsets[5]) > math.radians(3)
    alive.set_state("listening")
    out, t = run(alive, t, 1.0)
    assert abs(out.offsets[3]) > math.radians(5)
    # the speech sway is added on top
    alive.set_sway((0.0, 0.0, 0.0, 0.0, 0.0, 0.05))
    assert alive.step(t, 0.04).offsets[5] > out.offsets[5] + 0.03
    # not allowed (emergency stop, motors off, not talking): one zero, then nothing
    allowed["on"] = False
    assert alive.step(t, 0.04) == Live(ZERO)
    assert alive.step(t, 0.04) is None


def test_speaking_returns_to_idle():
    alive = AliveMotion(lambda live: None, lambda: True)
    alive.speaking_until(10.0)
    assert alive.state == "speaking"
    alive.step(9.0, 0.04)
    assert alive.state == "speaking"
    alive.step(10.5, 0.04)
    assert alive.state == "idle"


async def test_brain_sends_live_offsets_while_talking_and_stops_on_estop(http):
    world = FakeWorld("[happy] Hi there, nice to see you.")
    await world.start()
    brain, robot, phone, task = await start_brain(world, http)
    try:
        assert await wait_for(lambda: len(world.offsets) >= 10, 6)
        brain.hearing(True)
        assert brain.alive.state == "listening"
        await brain.offline._reply_to(SEGMENT)
        assert brain.alive.state in ("speaking", "idle")
        await brain.run_action("emergency_stop", {})
        await asyncio.sleep(0.3)
        n = len(world.offsets)
        await asyncio.sleep(0.5)
        assert len(world.offsets) == n               # nothing more after the stop
        assert world.offsets[-1] == [0, 0, 0, 0, 0, 0]
        assert all(abs(v) < 0.3 for o in world.offsets for v in o)
    finally:
        await stop_brain(brain, robot, task)
        await world.stop()


# ---------------------------------------------------------------------- voice styles

def test_voice_pitch_and_length():
    rate = 22050
    t = np.arange(rate) / rate
    tone = (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    for name in ("small", "cute", "gentle", "playful"):
        style = voices.get(name)
        out = voices.apply(tone, rate, style, 24000)
        assert abs(out.size - round(rate / (rate * style.pitch) * 24000)) <= 2
        spectrum = np.abs(np.fft.rfft(out * np.hanning(out.size)))
        peak = np.argmax(spectrum) * 24000 / out.size
        assert abs(peak - 220 * style.pitch) < 6, (name, peak)
        assert np.max(np.abs(out)) <= 1.0
    # Piper is asked to speak slower by the pitch factor, so the final speed is style.speed
    cute = voices.get("cute")
    assert math.isclose(voices.synth_speed(cute) * cute.pitch, cute.speed)
    assert voices.get("nonsense").name == "normal"


def test_style_personality_reaches_the_prompt():
    cfg = Config(voice_style="playful")
    text = tools.system_prompt(True, voices.get(cfg.voice_style).personality)
    assert "playful robot" in text and tools.MOVE_TAG_HELP in text


async def test_choose_voice_from_the_app_and_http(http, tmp_path):
    world = FakeWorld("[happy] Hi.")
    await world.start()
    env = tmp_path / "brain.env"
    env.write_text("PHONE_TOKEN=tok\nVOICE_STYLE=normal\n")
    cfg = load_config(env)
    cfg.daemon_url = f"http://127.0.0.1:{world.port}"
    robot = Robot(cfg.daemon_url, http)
    brain = Brain(cfg, http, robot, FakeModels())
    brain.env_path = env
    app = create_app(brain, cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        base = f"http://127.0.0.1:{port}"
        async with http.get(base + "/voice?token=tok") as r:
            data = await r.json()
            assert data["voice_style"] == "normal" and len(data["voices"]) == 5
        async with http.post(base + "/voice?style=cute&token=tok") as r:
            data = await r.json()
            assert r.status == 200 and data["saved"] and data["label"] == "Cute robot"
        assert "VOICE_STYLE=cute" in env.read_text() and brain.status_message()["voice_style"] == "cute"
        async with http.post(base + "/voice?style=loud&token=tok") as r:
            assert r.status == 400
        async with http.post(base + "/voice?style=cute") as r:
            assert r.status == 401
        phone = FakePhone()
        await brain.on_phone_event(phone, {"t": "set_voice", "style": "gentle"})
        assert phone.messages[-1]["ok"] and "VOICE_STYLE=gentle" in env.read_text()
    finally:
        await runner.cleanup()
        await world.stop()


def test_bad_voice_style_in_env(tmp_path):
    env = tmp_path / "brain.env"
    env.write_text("VOICE_STYLE=loud\n")
    with pytest.raises(SystemExit):
        load_config(env)
