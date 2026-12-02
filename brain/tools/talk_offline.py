"""Talk to the offline brain without the phone: the robot hears a question, thinks and answers.

The question is spoken by the robot's own voice (or read from a WAV file), then goes through the
same voice detector, speech recognition, language model and voice as a real conversation. The
answer is saved to reply.wav.

    venv/bin/python tools/talk_offline.py --ask "What can you do?"
    venv/bin/python tools/talk_offline.py --wav question.wav
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import aiohttp
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reachy_brain import tools  # noqa: E402
from reachy_brain.audio import PHONE_IN_RATE, PHONE_OUT_RATE, float_to_pcm16, resample  # noqa: E402
from reachy_brain.config import load_config  # noqa: E402
from reachy_brain.offline import OfflineConversation, OfflineModels  # noqa: E402
from reachy_brain.robot import Robot  # noqa: E402


class Events:
    """Collects what the conversation would send to the phone."""

    def __init__(self) -> None:
        self.audio = bytearray()
        self.first_audio = None
        self.done_at = None
        self.done = asyncio.Event()

    def user_text(self, text: str) -> None:
        print(f"You said:  {text}")

    def bot_text(self, text: str) -> None:
        print(f"Robot:     {text.strip()}")

    def bot_audio(self, pcm: bytes) -> None:
        if self.first_audio is None:
            self.first_audio = time.monotonic()
        self.audio.extend(pcm)

    def turn_complete(self) -> None:
        self.done_at = time.monotonic()
        self.done.set()

    def interrupted(self) -> None:
        print("(interrupted)")

    def error(self, message: str) -> None:
        print(f"Problem:   {message}")


def read_wav_16k(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        rate, channels = w.getframerate(), w.getnchannels()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    samples = pcm.reshape(-1, channels)[:, 0].astype(np.float32) / 32768.0
    return resample(samples, rate, PHONE_IN_RATE)


async def warm_up(http: aiohttp.ClientSession, url: str) -> float:
    """Let the language model read its instructions once, as it must after every start."""
    body = {"messages": [{"role": "system", "content": tools.OFFLINE_SYSTEM_PROMPT},
                         {"role": "user", "content": "Hello"}],
            "stream": True, "max_tokens": 1, "cache_prompt": True}
    start = time.monotonic()
    async with http.post(url.rstrip("/") + "/v1/chat/completions", json=body,
                         timeout=aiohttp.ClientTimeout(total=300)) as resp:
        resp.raise_for_status()
        async for _ in resp.content:
            pass
    return time.monotonic() - start


async def main() -> None:
    parser = argparse.ArgumentParser(description="Talk to the offline brain from the terminal.")
    parser.add_argument("--ask", default="What can you do?", help="question, spoken by the robot's own voice")
    parser.add_argument("--wav", help="a WAV file with your own recorded question instead")
    parser.add_argument("--config", default="brain.env")
    parser.add_argument("--out", default="reply.wav")
    parser.add_argument("--robot", action="store_true",
                        help="also send the moves to the robot daemon at DAEMON_URL")
    args = parser.parse_args()

    cfg = load_config(Path(args.config))
    models = OfflineModels(cfg)
    executor = ThreadPoolExecutor(max_workers=2)
    loop = asyncio.get_running_loop()

    start = time.monotonic()
    await loop.run_in_executor(executor, models.load)
    print(f"Voice detector, speech recognition and voice loaded in {time.monotonic() - start:.1f} s")

    if args.wav:
        question = read_wav_16k(Path(args.wav))
    else:
        audio, rate = await loop.run_in_executor(executor, models.synthesize, args.ask)
        question = resample(audio, rate, PHONE_IN_RATE)
    half_second = np.zeros(PHONE_IN_RATE // 2, dtype=np.float32)
    pcm = float_to_pcm16(np.concatenate([half_second, question, half_second, half_second]))

    events = Events()
    async with aiohttp.ClientSession() as http:
        robot = Robot(cfg.daemon_url, http) if args.robot else None
        if robot is not None:
            online = await robot.check_online()
            print(f"Robot daemon {'online' if online else 'NOT reachable'} at {cfg.daemon_url}")

        def run_tool(name: str, tool_args: dict) -> None:
            print(f"Move:      {name} {tool_args}")
            if robot is not None:
                print(f"           robot: {robot.execute_tool(name, tool_args)}")

        try:
            took = await warm_up(http, cfg.llm_url)
            print(f"Language model read its instructions in {took:.1f} s (needed once after each start)")
        except Exception as e:  # the conversation below reports the problem out loud
            print(f"Language model not reachable at {cfg.llm_url}: {e}")
        conversation = OfflineConversation(
            cfg, models, http, events, run_tool, executor)
        stopped_talking = time.monotonic()
        for i in range(0, len(pcm), 640):  # 20 ms pieces, as the phone sends them
            conversation.feed_audio(pcm[i:i + 640])
        try:
            await asyncio.wait_for(events.done.wait(), timeout=180)
        except asyncio.TimeoutError:
            print("No answer within 3 minutes.")
        await conversation.close()
        if robot is not None:  # let the move requests reach the daemon before closing
            await asyncio.gather(*list(robot._tasks), return_exceptions=True)
    executor.shutdown(wait=False)

    if events.first_audio is not None and events.done_at is not None:
        print(f"First sound {events.first_audio - stopped_talking:.1f} s after the question ended; "
              f"whole answer ready after {events.done_at - stopped_talking:.1f} s")
    with wave.open(args.out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(PHONE_OUT_RATE)
        w.writeframes(bytes(events.audio))
    print(f"Saved {args.out}: {len(events.audio) / 2 / PHONE_OUT_RATE:.1f} s of speech")


if __name__ == "__main__":
    asyncio.run(main())
