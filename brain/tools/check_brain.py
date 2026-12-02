"""Check the brain without the phone app, from the X5 itself or any PC on the same Wi-Fi.

    python tools/check_brain.py --host 127.0.0.1 --token YOUR_PHONE_TOKEN

It prints the brain's status, connects the way the phone does, asks for the greeting, prints what
the robot says and saves its voice to greeting.wav. Needs aiohttp (already in the brain's venv).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import wave

import aiohttp


async def run(host: str, port: int, token: str, seconds: float, out: str) -> int:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    base = f"http://{host}:{port}"
    async with aiohttp.ClientSession(headers=headers) as session:
        try:
            async with session.get(base + "/status", timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status == 401:
                    print("The brain refused the token. Use the PHONE_TOKEN from brain.env.")
                    return 1
                print("Status:", json.dumps(await r.json(), indent=2))
        except aiohttp.ClientError as e:
            print(f"Cannot reach the brain at {base}: {e}")
            return 1

        audio = bytearray()
        said, heard = [], []
        async with session.ws_connect(f"ws://{host}:{port}/phone") as ws:
            await ws.send_str(json.dumps({"t": "hello", "app": "check_brain", "greet": True}))
            silence = bytes(1280)  # 40 ms of 16 kHz silence, like a quiet microphone
            deadline = time.monotonic() + seconds
            done = False
            while time.monotonic() < deadline and not done:
                await ws.send_bytes(silence)
                try:
                    msg = await ws.receive(timeout=0.04)
                except asyncio.TimeoutError:
                    continue
                if msg.type == aiohttp.WSMsgType.BINARY:
                    audio.extend(msg.data)
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    event = json.loads(msg.data)
                    kind = event.get("t")
                    if kind == "status":
                        print(f"[brain] {event.get('brain')}: {event.get('detail')}  robot={event.get('robot')}")
                    elif kind == "bot_text":
                        said.append(event.get("text", ""))
                    elif kind == "user_text":
                        heard.append(event.get("text", ""))
                    elif kind == "tool":
                        print(f"[tool] {event.get('name')} {event.get('args')}")
                    elif kind == "error":
                        print(f"[error] {event.get('message')}")
                    elif kind == "turn_complete" and audio:
                        done = True
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    break

    print("Robot said:", "".join(said).strip() or "(nothing)")
    if heard:
        print("Robot heard:", " ".join(heard))
    if audio:
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(bytes(audio))
        print(f"Saved {len(audio) / 48000:.1f} s of the robot's voice to {out}")
        return 0
    print("No voice came back. Check the brain's log: journalctl -u reachy-brain -f")
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the Reachy X5 brain without the phone app.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default="")
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--out", default="greeting.wav")
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.host, args.port, args.token, args.seconds, args.out)))


if __name__ == "__main__":
    main()
