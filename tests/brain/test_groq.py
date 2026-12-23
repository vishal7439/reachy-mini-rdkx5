"""Tests for the Groq online brain (0.3.1, still true in 0.4), run on a PC with fake Groq and llama servers."""

import asyncio
import json
import os
import sys
import logging
import time
from pathlib import Path
from typing import Any, Dict, List

import aiohttp
import numpy as np
import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain"))

from reachy_brain import __version__  # noqa: E402
from reachy_brain import tools  # noqa: E402
from reachy_brain.app import Brain  # noqa: E402
from reachy_brain.config import Config, load_config  # noqa: E402
from reachy_brain.groq_llm import GroqLlm, OnlineLlmFailed  # noqa: E402
from reachy_brain.offline import OfflineConversation, sentence_cut  # noqa: E402
from reachy_brain.robot import Robot  # noqa: E402

KEY = "gsk_test_key_123"


# ---------------------------------------------------------------------- fakes

class FakeVad:
    def accept_waveform(self, w): pass
    def is_speech_detected(self): return False
    def empty(self): return True


class FakeModels:
    loaded = True
    error = ""

    def __init__(self, heard="What is your name?"):
        self.heard = heard

    def load(self): pass
    def new_vad(self): return FakeVad()
    def transcribe(self, samples): return self.heard
    def synthesize(self, text, speed=None): return np.zeros(2205, dtype=np.float32), 22050


class Events:
    def __init__(self):
        self.texts: List[str] = []
        self.errors: List[str] = []
        self.used: List[bool] = []
        self.failed: List[str] = []
        self.audio = 0

    def bot_audio(self, pcm): self.audio += len(pcm)
    def user_text(self, t): pass
    def bot_text(self, t): self.texts.append(t)
    def interrupted(self): pass
    def turn_complete(self): pass
    def error(self, m): self.errors.append(m)
    def llm_used(self, online): self.used.append(online)
    def online_failed(self, reason): self.failed.append(reason)


def sse(chunks: List[Dict[str, Any]]) -> bytes:
    out = b""
    for c in chunks:
        out += b"data: " + json.dumps(c).encode() + b"\n\n"
    return out + b"data: [DONE]\n\n"


class Servers:
    """A fake Groq API and a fake llama-server on one local port."""

    def __init__(self):
        self.groq_mode = "ok"   # ok | 429 | 401 | 500 | 400
        self.groq_calls: List[Dict[str, Any]] = []
        self.groq_auth: List[str] = []
        self.local_calls: List[Dict[str, Any]] = []
        self.runner = None
        self.port = 0

    async def groq(self, request):
        body = await request.json()
        self.groq_calls.append(body)
        self.groq_auth.append(request.headers.get("Authorization", ""))
        if self.groq_mode == "429":
            return web.json_response({"error": {"message": "Rate limit reached"}}, status=429,
                                     headers={"Retry-After": "7"})
        if self.groq_mode == "401":
            return web.json_response({"error": {"message": "Invalid API Key"}}, status=401)
        if self.groq_mode == "500":
            return web.json_response({"error": {"message": "oops"}}, status=500)
        if self.groq_mode == "400":
            return web.json_response({"error": {"message": "model not found"}}, status=400)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(sse([
            {"choices": [{"delta": {"role": "assistant", "reasoning": "The user asks my name."}}]},
            {"choices": [{"delta": {"content": "[happy] I'm Reachy Mini, "}}]},
            {"choices": [{"delta": {"content": "and Groq wrote this. Nice to meet you!"}}]},
        ]))
        await resp.write_eof()
        return resp

    async def local(self, request):
        body = await request.json()
        self.local_calls.append(body)
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(sse([{"choices": [{"delta": {"content": "[happy] This is the local answer."}}]}]))
        await resp.write_eof()
        return resp

    async def start(self):
        app = web.Application()
        app.router.add_post("/openai/v1/chat/completions", self.groq)
        app.router.add_post("/v1/chat/completions", self.local)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    async def stop(self):
        await self.runner.cleanup()


def make_cfg(port: int, **kw) -> Config:
    cfg = Config(groq_api_key=KEY,
                 groq_url=f"http://127.0.0.1:{port}/openai/v1",
                 llm_url=f"http://127.0.0.1:{port}", daemon_url="http://127.0.0.1:9",
                 sway=False)
    for k, v in kw.items():
        setattr(cfg, k, v)
    return cfg


@pytest.fixture
async def env():
    s = Servers()
    await s.start()
    http = aiohttp.ClientSession()
    yield s, http
    await http.close()
    await s.stop()


def conversation(cfg, http, events, online=None, allow_local=True, heard="What is your name?"):
    from concurrent.futures import ThreadPoolExecutor
    return OfflineConversation(cfg, FakeModels(heard), http, events, lambda n, a: None,
                               ThreadPoolExecutor(max_workers=1), online=online, allow_local=allow_local)


SEGMENT = np.zeros(16000, dtype=np.float32)


# ---------------------------------------------------------------------- conversation level

async def test_groq_writes_the_reply(env):
    s, http = env
    cfg = make_cfg(s.port)
    ev = Events()
    conv = conversation(cfg, http, ev, online=GroqLlm(cfg))
    await conv._reply_to(SEGMENT)
    spoken = "".join(ev.texts)
    assert "Groq wrote this" in spoken and "[happy]" not in spoken
    assert "The user asks" not in spoken          # reasoning is never spoken
    assert ev.used == [True] and not s.local_calls
    body = s.groq_calls[0]
    assert body["model"] == "openai/gpt-oss-20b"
    assert body["reasoning_effort"] == "low" and body["include_reasoning"] is False
    assert body["stream"] is True and body["max_completion_tokens"] == 512
    assert "cache_prompt" not in body             # llama.cpp-only field never goes to Groq
    assert body["messages"][0]["content"] == tools.system_prompt(True)
    assert tools.MOVE_TAG_HELP in body["messages"][0]["content"]
    assert s.groq_auth[0] == f"Bearer {KEY}"
    assert ev.audio > 0


async def test_limit_falls_back_to_local_and_pauses_groq(env):
    s, http = env
    s.groq_mode = "429"
    cfg = make_cfg(s.port)
    groq = GroqLlm(cfg)
    ev = Events()
    conv = conversation(cfg, http, ev, online=groq)
    await conv._reply_to(SEGMENT)
    assert "local answer" in "".join(ev.texts)
    assert ev.used == [False] and len(s.local_calls) == 1
    assert "limit" in ev.failed[0] and "7 s" in ev.failed[0]
    assert not groq.ready() and 5 < groq.wait_s() <= 7
    # the next reply skips Groq while it is paused
    await conv._reply_to(SEGMENT)
    assert len(s.groq_calls) == 1 and len(s.local_calls) == 2
    # after the pause Groq is asked again
    groq._retry_at = time.monotonic() - 1
    s.groq_mode = "ok"
    await conv._reply_to(SEGMENT)
    assert len(s.groq_calls) == 2 and ev.used[-1] is True and groq.last_error == ""


async def test_local_answer_keeps_the_offline_request_unchanged(env):
    s, http = env
    cfg = make_cfg(s.port, groq_api_key="")
    ev = Events()
    conv = conversation(cfg, http, ev, online=None)
    await conv._reply_to(SEGMENT)
    body = s.local_calls[0]
    assert body["cache_prompt"] is True and body["max_tokens"] == 80
    assert body["messages"][0]["content"] == tools.system_prompt(False)
    assert ev.used == [] and not s.groq_calls


async def test_online_only_says_it_cannot_reach_groq(env):
    s, http = env
    s.groq_mode = "401"
    cfg = make_cfg(s.port, brain_mode="online")
    groq = GroqLlm(cfg)
    ev = Events()
    conv = conversation(cfg, http, ev, online=groq, allow_local=False)
    await conv._reply_to(SEGMENT)
    assert "can't reach my online brain" in "".join(ev.texts)
    assert not s.local_calls
    assert "API key" in ev.failed[0] and groq.wait_s() > 500


async def test_no_internet_falls_back(env):
    s, http = env
    cfg = make_cfg(s.port, groq_url="http://127.0.0.1:9/openai/v1")  # nothing listens there
    groq = GroqLlm(cfg)
    ev = Events()
    conv = conversation(cfg, http, ev, online=groq)
    await conv._reply_to(SEGMENT)
    assert "local answer" in "".join(ev.texts)
    assert ev.failed[0].startswith("Cannot reach Groq") and 15 < groq.wait_s() <= 20


@pytest.mark.parametrize("mode,words", [("500", "server error"), ("400", "GROQ_MODEL")])
async def test_other_errors(env, mode, words):
    s, http = env
    s.groq_mode = mode
    cfg = make_cfg(s.port)
    ev = Events()
    conv = conversation(cfg, http, ev, online=GroqLlm(cfg))
    await conv._reply_to(SEGMENT)
    assert words in ev.failed[0] and "local answer" in "".join(ev.texts)


async def test_qwen_model_request_hides_thinking(env):
    s, http = env
    cfg = make_cfg(s.port, groq_model="qwen/qwen3.8-27b")
    ev = Events()
    conv = conversation(cfg, http, ev, online=GroqLlm(cfg))
    await conv._reply_to(SEGMENT)
    body = s.groq_calls[0]
    assert body["reasoning_format"] == "hidden" and body["reasoning_effort"] == "low"
    assert "include_reasoning" not in body


# ---------------------------------------------------------------------- settings

def test_config_and_secret_hiding(tmp_path):
    env_file = tmp_path / "brain.env"
    # old 0.2/0.3 lines (Gemini, ONLINE_PROVIDER, NET_CHECK) are simply ignored now
    env_file.write_text("GEMINI_API_KEY=AIzaOLD\nONLINE_PROVIDER=groq\nNET_CHECK_SECONDS=20\n"
                        "GROQ_API_KEY=gsk_secret_value\nGROQ_MODEL=openai/gpt-oss-120b\nBRAIN_MODE=auto\n")
    cfg = load_config(env_file)
    assert cfg.groq_model == "openai/gpt-oss-120b"
    text = cfg.summary()
    assert "gsk_secret_value" not in text and "GROQ_API_KEY = (set)" in text
    assert "GEMINI" not in text and "AIzaOLD" not in text


def test_gemini_is_gone_and_speed_defaults():
    cfg = Config()
    assert not any(n.startswith("gemini") for n in vars(cfg))
    assert cfg.offline_silence_ms == 350 and cfg.offline_threads == 4 and cfg.fast_start is True
    brain_dir = Path(__file__).resolve().parents[2] / "brain" / "reachy_brain"
    assert not (brain_dir / "gemini.py").exists()


def test_fast_start_cuts_at_the_first_comma():
    text = "[happy] Sure thing, here is a long answer that goes on. More"
    assert text[:sentence_cut(text, first=True)] == "[happy] Sure thing, "
    assert text[:sentence_cut(text)] == "[happy] Sure thing, here is a long answer that goes on. "
    # too short before the comma: wait for more
    assert sentence_cut("[happy] Hi, there", first=True) == -1
    # a full stop that comes first still wins
    assert sentence_cut("[yes] Of course. Then, more", first=True) == len("[yes] Of course. ")


def test_qwen_model_can_skip_thinking():
    cfg = Config(groq_model="qwen/qwen3.8-27b", groq_reasoning_effort="none", groq_api_key=KEY)
    body = GroqLlm(cfg).body([])
    assert body["reasoning_effort"] == "none" and body["reasoning_format"] == "hidden"
    assert "include_reasoning" not in body
    gpt = GroqLlm(Config(groq_reasoning_effort="none")).body([])
    assert gpt["reasoning_effort"] == "low"  # gpt-oss has no "none"


async def test_timing_line_and_typed_text(env, caplog):
    s, http = env
    cfg = make_cfg(s.port)
    ev = Events()
    conv = conversation(cfg, http, ev, online=GroqLlm(cfg))
    with caplog.at_level(logging.INFO, logger="reachy_brain.offline"):
        await conv._reply_to(SEGMENT)
    line = [r.getMessage() for r in caplog.records if "Reply timing" in r.getMessage()]
    assert line and line[0].startswith("Reply timing (Groq): speech to text")
    assert "0.35 s of that is the end-of-speech pause" in line[0]
    # fast start: the first spoken piece ends at the comma
    assert ev.texts[0] == "I'm Reachy Mini, "
    # a typed question is answered like a spoken one
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="reachy_brain.offline"):
        conv._speaking_until = 0.0  # the first reply has finished playing
        assert conv.ask_text("Tell me a joke")
        await conv._turn
    assert any("Heard: Tell me a joke" in r.getMessage() for r in caplog.records)
    assert len(s.groq_calls) == 2


def test_retry_after_is_clamped():
    assert GroqLlm.refused(429, "", "100000").retry_s == 3600
    assert GroqLlm.refused(429, "", "1").retry_s == 5
    assert GroqLlm.refused(429, "", "soon").retry_s == 60


# ---------------------------------------------------------------------- whole brain

class FakePhone:
    def __init__(self):
        self.messages: List[Dict[str, Any]] = []
        self.audio = 0

    def send_json(self, m): self.messages.append(m)
    def send_audio(self, pcm): self.audio += len(pcm)
    def drop_audio(self): pass
    async def close(self, code=1000, message=b""): pass


async def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


async def test_brain_runs_groq_then_backup_then_groq(env):
    s, http = env
    cfg = make_cfg(s.port)
    brain = Brain(cfg, http, Robot(cfg.daemon_url, http), FakeModels())
    phone = FakePhone()
    brain.phone = phone
    brain.talking = True
    task = asyncio.create_task(brain._run_conversation(greet=True))
    try:
        assert await wait_for(lambda: brain.offline is not None)
        st = brain.status_message()
        assert st["brain"] == "online" and st["online_provider"] == "groq" and st["version"] == __version__
        assert st["online_model"] == "openai/gpt-oss-20b" and "Groq" in st["detail"]
        assert await wait_for(lambda: any(m.get("t") == "bot_text" and "Hello" in m.get("text", "")
                                          for m in phone.messages))  # greeting
        await brain.offline._reply_to(SEGMENT)
        assert any("Groq wrote this" in m.get("text", "") for m in phone.messages if m.get("t") == "bot_text")
        # Groq hits its limit: the reply comes from the local model and the app is told
        s.groq_mode = "429"
        await brain.offline._reply_to(SEGMENT)
        assert brain.mode == "offline" and "limit" in brain.detail
        assert any(m.get("t") == "error" and "limit" in m.get("message", "") for m in phone.messages)
        # the limit is over: back online on the next reply
        brain.groq._retry_at = time.monotonic() - 1
        s.groq_mode = "ok"
        await brain.offline._reply_to(SEGMENT)
        assert brain.mode == "online"
        # no secret in anything sent to the phone
        assert KEY not in json.dumps(phone.messages)
        # switching to online-only needs the Groq key, not the Gemini key
        result = await brain.set_brain_mode("online")
        assert result["ok"] is True
    finally:
        brain.phone = None
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        brain.executor.shutdown(wait=False)


async def test_brain_without_groq_key_uses_offline(env):
    s, http = env
    cfg = make_cfg(s.port, groq_api_key="")
    brain = Brain(cfg, http, Robot(cfg.daemon_url, http), FakeModels())
    phone = FakePhone()
    brain.phone = phone
    brain.talking = True
    task = asyncio.create_task(brain._run_conversation(greet=False))
    try:
        assert await wait_for(lambda: brain.offline is not None)
        assert brain.mode == "offline" and "no Groq key" in brain.detail
        assert (await brain.set_brain_mode("online"))["error"] == "GROQ_API_KEY is empty in brain.env"
    finally:
        brain.phone = None
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        brain.executor.shutdown(wait=False)
