"""Online brain: one Gemini Live conversation, run from the RDK X5.

Same wire protocol as the phone app's GeminiLiveClient.kt (https://ai.google.dev/api/live): the
phone's microphone audio is forwarded as 16 kHz PCM, Gemini's 24 kHz voice comes back, and tool
calls are answered at once because this Live model waits for every tool answer.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from typing import Any, Callable, Dict, Optional
from urllib.parse import quote

import aiohttp

from . import tools
from .config import Config

log = logging.getLogger("reachy_brain.gemini")

LIVE_URL = ("wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")

# 1007: invalid argument (for example a bad API key). 1008: policy (for example an unknown model).
PERMANENT_CLOSE_CODES = {1007, 1008}


class GeminiFailure(Exception):
    """Online cannot go on. network=True means the internet (or Google) could not be reached."""

    def __init__(self, reason: str, network: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.network = network


class GeminiLive:
    def __init__(self, cfg: Config, http: aiohttp.ClientSession, events: Any,
                 tool_handler: Callable[[str, Dict[str, Any]], Dict[str, Any]]) -> None:
        self.cfg = cfg
        self.http = http
        self.events = events
        self.tool_handler = tool_handler
        self.resume_handle: Optional[str] = None
        self._ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self._ready = False
        self._stopping = False
        self._model_turn = False
        self._go_away = False
        self._audio: "asyncio.Queue[bytes]" = asyncio.Queue(maxsize=100)
        self._send_lock = asyncio.Lock()

    # ------------------------------------------------------------------ used by the brain

    @property
    def ready(self) -> bool:
        return self._ready

    def feed_audio(self, pcm16: bytes) -> None:
        """Microphone audio from the phone (16 kHz PCM16). Dropped until the session is ready."""
        if not self._ready:
            return
        if self._audio.full():
            try:
                self._audio.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self._audio.put_nowait(pcm16)

    async def send_text(self, text: str) -> None:
        await self._send_json({"realtimeInput": {"text": text}})

    async def stop(self) -> None:
        self._stopping = True
        ws = self._ws
        if ws is not None and not ws.closed:
            await ws.close()

    async def run(self, greet: bool) -> None:
        """Keeps the conversation going (reconnecting with session resumption) until stop().

        Raises GeminiFailure when online cannot continue, so the brain can switch to offline.
        """
        quick_failures = 0
        while not self._stopping:
            started = time.monotonic()
            try:
                await self._session(greet)
                greet = False
            except GeminiFailure as failure:
                if self._stopping:
                    return
                if not failure.network and self.resume_handle is not None:
                    log.info("Could not resume the old session (%s); starting a fresh one", failure.reason)
                    self.resume_handle = None
                    continue
                raise
            if self._stopping:
                return
            # The connection ended (time limit, goAway, server restart): reconnect and resume.
            quick_failures = 0 if time.monotonic() - started > 30 else quick_failures + 1
            if quick_failures > 5:
                raise GeminiFailure("Gemini keeps closing the session", network=False)
            await asyncio.sleep(0.2 if quick_failures <= 1 else float(quick_failures))

    # ------------------------------------------------------------------ one connection

    def _url(self) -> str:
        base = self.cfg.gemini_ws_url or LIVE_URL
        separator = "&" if "?" in base else "?"
        return f"{base}{separator}key={quote(self.cfg.gemini_api_key, safe='')}"

    async def _session(self, greet: bool) -> None:
        try:
            ws = await asyncio.wait_for(
                self.http.ws_connect(self._url(), heartbeat=10, max_msg_size=32 * 1024 * 1024),
                timeout=15,
            )
        except aiohttp.WSServerHandshakeError as e:
            network = e.status == 429 or e.status >= 500
            raise GeminiFailure(f"Gemini refused the connection (HTTP {e.status})", network=network) from None
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            raise GeminiFailure(f"Cannot reach Gemini: {e or type(e).__name__}", network=True) from None

        self._ws = ws
        self._model_turn = False
        self._go_away = False
        sender: Optional["asyncio.Task[None]"] = None
        close_code: Optional[int] = None
        close_reason = ""
        try:
            await self._send_json(self._setup_message())
            setup_deadline = time.monotonic() + 15
            while True:
                timeout = None if self._ready else max(0.1, setup_deadline - time.monotonic())
                try:
                    msg = await asyncio.wait_for(ws.receive(), timeout=timeout)
                except asyncio.TimeoutError:
                    raise GeminiFailure("Gemini did not answer the session setup", network=True) from None
                if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                    raw = msg.data if isinstance(msg.data, str) else msg.data.decode("utf-8", "replace")
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        continue
                    if "setupComplete" in data and not self._ready:
                        self._ready = True
                        while not self._audio.empty():  # drop audio from before the session
                            self._audio.get_nowait()
                        sender = asyncio.create_task(self._audio_sender(ws))
                        self.events.online_ready(self.cfg.gemini_model)
                        if greet:
                            await self.send_text(tools.GREETING_REQUEST)
                    await self._handle(ws, data)
                elif msg.type == aiohttp.WSMsgType.CLOSE:
                    close_code = int(msg.data) if msg.data is not None else ws.close_code
                    close_reason = str(msg.extra or "")
                    break
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
                    break
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    if not self._stopping:
                        error = ws.exception()
                        if isinstance(error, (asyncio.TimeoutError, aiohttp.ServerTimeoutError)):
                            reason = "Lost the connection to Gemini (no answer from the internet)"
                        else:
                            reason = f"Lost the connection to Gemini ({error or 'network error'})"
                        raise GeminiFailure(reason, network=True)
                    break
        finally:
            self._ready = False
            self._ws = None
            if sender is not None:
                sender.cancel()
            if not ws.closed:
                await ws.close()

        close_code = close_code if close_code is not None else ws.close_code
        if not self._stopping and close_code in PERMANENT_CLOSE_CODES:
            raise GeminiFailure(f"{close_reason or 'Gemini closed the session'} ({close_code})", network=False)
        log.info("Gemini connection ended (%s %s)", close_code, close_reason)

    async def _audio_sender(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while True:
            pcm = await self._audio.get()
            b64 = base64.b64encode(pcm).decode("ascii")
            async with self._send_lock:
                if ws.closed:
                    return
                await ws.send_str('{"realtimeInput":{"audio":{"data":"' + b64 +
                                  '","mimeType":"audio/pcm;rate=16000"}}}')

    async def _send_json(self, message: Dict[str, Any]) -> None:
        ws = self._ws
        if ws is None or ws.closed:
            return
        async with self._send_lock:
            await ws.send_str(json.dumps(message))

    def _setup_message(self) -> Dict[str, Any]:
        model = self.cfg.gemini_model
        setup: Dict[str, Any] = {
            "model": model if model.startswith("models/") else f"models/{model}",
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.cfg.gemini_voice}}},
            },
            "systemInstruction": {"parts": [{"text": tools.SYSTEM_PROMPT}]},
            "tools": tools.declarations(),
            "realtimeInputConfig": {
                "automaticActivityDetection": {
                    "disabled": False,
                    "endOfSpeechSensitivity": "END_SENSITIVITY_HIGH",
                    "silenceDurationMs": self.cfg.gemini_silence_ms,
                },
                "activityHandling": "START_OF_ACTIVITY_INTERRUPTS",
            },
            "inputAudioTranscription": {},
            "outputAudioTranscription": {},
            "contextWindowCompression": {"slidingWindow": {}},
            "sessionResumption": {"handle": self.resume_handle} if self.resume_handle else {},
        }
        return {"setup": setup}

    async def _handle(self, ws: aiohttp.ClientWebSocketResponse, data: Dict[str, Any]) -> None:
        content = data.get("serverContent")
        if isinstance(content, dict):
            for part in (content.get("modelTurn") or {}).get("parts") or []:
                inline = part.get("inlineData") or {}
                if str(inline.get("mimeType", "")).startswith("audio/pcm") and inline.get("data"):
                    self._model_turn = True
                    self.events.bot_audio(base64.b64decode(inline["data"]))
            heard = (content.get("inputTranscription") or {}).get("text")
            if heard:
                self.events.user_text(heard)
            said = (content.get("outputTranscription") or {}).get("text")
            if said:
                self.events.bot_text(said)
            if content.get("interrupted"):
                self._model_turn = False
                self.events.interrupted()
            if content.get("turnComplete"):
                self._model_turn = False
                self.events.turn_complete()
                if self._go_away:
                    await ws.close()  # move to a fresh connection between turns

        tool_call = data.get("toolCall")
        if isinstance(tool_call, dict):
            for call in tool_call.get("functionCalls") or []:
                name = str(call.get("name", ""))
                args = call.get("args") or {}
                try:
                    result = self.tool_handler(name, args)
                except Exception as e:  # never leave the model waiting
                    log.exception("Tool %s failed", name)
                    result = {"error": str(e) or type(e).__name__}
                await self._send_json({"toolResponse": {"functionResponses": [
                    {"id": call.get("id", ""), "name": name, "response": result}
                ]}})

        update = data.get("sessionResumptionUpdate")
        if isinstance(update, dict) and update.get("resumable") and update.get("newHandle"):
            self.resume_handle = str(update["newHandle"])

        if "goAway" in data:
            self._go_away = True
            if not self._model_turn:
                await ws.close()
