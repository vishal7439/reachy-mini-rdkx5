"""Offline brain: everything runs on the RDK X5, no internet needed.

Silero VAD finds when you speak, SenseVoice turns it into text, a small Qwen model (served by
llama.cpp's llama-server) writes the answer, and a Piper voice speaks it. VAD, ASR and TTS run
through sherpa-onnx; the language model is a separate process, so it can be swapped freely.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from concurrent.futures import Executor
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

import aiohttp
import numpy as np

from . import tools
from .audio import PHONE_IN_RATE, PHONE_OUT_RATE, chunks, float_to_pcm16, pcm16_to_float, resample
from .config import Config

log = logging.getLogger("reachy_brain.offline")

VAD_WINDOW = 512                 # samples per VAD step (32 ms at 16 kHz)
MIN_SEGMENT_S = 0.3              # shorter sounds (clicks, coughs) are ignored
BARGE_IN_WINDOWS = 8             # extra 32 ms windows of speech needed to interrupt the robot
CHUNK_BYTES = PHONE_OUT_RATE * 2 // 10   # 100 ms of 24 kHz PCM16 per message to the phone


class LlmUnavailable(Exception):
    pass


class OfflineModels:
    """VAD, speech recognition and text-to-speech, loaded once (it takes a few seconds)."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.loaded = False
        self.error = ""
        self._so: Any = None
        self._vad_config: Any = None
        self._asr: Any = None
        self._tts: Any = None

    # Paths -------------------------------------------------------------------------------

    def _asr_files(self) -> Tuple[Path, Path]:
        folder = self.cfg.model_file(self.cfg.asr_model_dir)
        model = folder / "model.int8.onnx"
        if not model.exists():
            model = folder / "model.onnx"
        return model, folder / "tokens.txt"

    def _tts_files(self) -> Tuple[Path, Path, Path]:
        folder = self.cfg.model_file(self.cfg.tts_model_dir)
        candidates = sorted(p for p in folder.glob("*.onnx")) if folder.is_dir() else []
        model = candidates[0] if candidates else folder / "voice.onnx"
        return model, folder / "tokens.txt", folder / "espeak-ng-data"

    def missing_files(self) -> List[str]:
        needed = [self.cfg.model_file(self.cfg.vad_model), *self._asr_files(), *self._tts_files()]
        return [str(p) for p in needed if not p.exists()]

    # Loading -----------------------------------------------------------------------------

    def load(self) -> None:
        """Blocking: run it in a worker thread."""
        missing = self.missing_files()
        if missing:
            self.error = "Offline models are missing: " + ", ".join(missing) + \
                " (run scripts/download_offline_models.sh)"
            raise RuntimeError(self.error)
        try:
            import sherpa_onnx as so
        except ImportError:
            self.error = 'sherpa-onnx is not installed (pip install "sherpa-onnx==1.13.8")'
            raise RuntimeError(self.error) from None
        self._so = so
        threads = max(1, self.cfg.offline_threads)

        self._vad_config = so.VadModelConfig(
            silero_vad=so.SileroVadModelConfig(
                model=str(self.cfg.model_file(self.cfg.vad_model)),
                threshold=0.5,
                min_silence_duration=max(0.2, self.cfg.offline_silence_ms / 1000.0),
                min_speech_duration=0.25,
                window_size=VAD_WINDOW,
                max_speech_duration=20,
            ),
            sample_rate=PHONE_IN_RATE,
            num_threads=1,
        )
        asr_model, asr_tokens = self._asr_files()
        self._asr = so.OfflineRecognizer.from_sense_voice(
            model=str(asr_model), tokens=str(asr_tokens), num_threads=threads,
            language=self.cfg.asr_language, use_itn=True,
        )
        tts_model, tts_tokens, espeak = self._tts_files()
        self._tts = so.OfflineTts(so.OfflineTtsConfig(
            model=so.OfflineTtsModelConfig(
                vits=so.OfflineTtsVitsModelConfig(model=str(tts_model), tokens=str(tts_tokens),
                                                  data_dir=str(espeak)),
                num_threads=threads,
            ),
            max_num_sentences=1,
        ))
        # A first synthesis checks the voice really works (sherpa-onnx 2.x dropped Piper's
        # built-in espeak frontend, which this needs).
        probe = self._tts.generate("Ready.", sid=0, speed=1.0)
        if len(probe.samples) == 0:
            self.error = 'The Piper voice produced no sound. Use "sherpa-onnx==1.13.8".'
            raise RuntimeError(self.error)
        self.loaded = True
        self.error = ""

    # Use ---------------------------------------------------------------------------------

    def new_vad(self) -> Any:
        return self._so.VoiceActivityDetector(self._vad_config, buffer_size_in_seconds=30)

    def transcribe(self, samples: np.ndarray) -> str:
        stream = self._asr.create_stream()
        stream.accept_waveform(PHONE_IN_RATE, samples)
        self._asr.decode_stream(stream)
        return str(stream.result.text or "").strip()

    def synthesize(self, text: str) -> Tuple[np.ndarray, int]:
        audio = self._tts.generate(text, sid=0, speed=self.cfg.tts_speed)
        return np.asarray(audio.samples, dtype=np.float32), int(audio.sample_rate)


_SENTENCE_END = re.compile(r"[.!?…]+[\"')\]]*\s|\n")
MIN_SENTENCE = 12
MAX_SENTENCE = 160


def sentence_cut(text: str) -> int:
    """Index where the first speakable sentence ends, or -1 to wait for more text."""
    for match in _SENTENCE_END.finditer(text):
        if match.end() >= MIN_SENTENCE:
            return match.end()
    if len(text) > MAX_SENTENCE:
        space = text.rfind(" ", 0, MAX_SENTENCE)
        return space + 1 if space > 0 else MAX_SENTENCE
    return -1


class OfflineConversation:
    """One conversation with the offline brain, fed with the phone's microphone audio."""

    def __init__(self, cfg: Config, models: OfflineModels, http: aiohttp.ClientSession, events: Any,
                 run_tool: Callable[[str, Dict[str, Any]], None], executor: Executor) -> None:
        self.cfg = cfg
        self.models = models
        self.http = http
        self.events = events
        self.run_tool = run_tool
        self.executor = executor
        self._vad = models.new_vad()
        self._pending = np.zeros(0, dtype=np.float32)
        self._history: List[Dict[str, str]] = []
        self._turn: Optional["asyncio.Task[None]"] = None
        self._speaking_until = 0.0
        self._speech_windows = 0
        self._latency_s = cfg.sway_latency_ms / 1000.0
        self._closed = False

    # ------------------------------------------------------------------ input

    def feed_audio(self, pcm16: bytes) -> None:
        if self._closed:
            return
        samples = pcm16_to_float(pcm16)
        self._pending = np.concatenate([self._pending, samples]) if self._pending.size else samples
        while self._pending.size >= VAD_WINDOW:
            window, self._pending = self._pending[:VAD_WINDOW], self._pending[VAD_WINDOW:]
            self._vad.accept_waveform(window)
            if self._vad.is_speech_detected():
                self._speech_windows += 1
                if (self.cfg.offline_barge_in and self._bot_active()
                        and self._speech_windows >= BARGE_IN_WINDOWS):
                    self.interrupt()
            else:
                self._speech_windows = 0
            while not self._vad.empty():
                segment = np.asarray(self._vad.front.samples, dtype=np.float32)
                self._vad.pop()
                self._on_segment(segment)

    def busy(self) -> bool:
        """Hearing speech, thinking or talking: the wake word timer must wait."""
        return self._speech_windows > 0 or self._bot_active()

    def _bot_active(self) -> bool:
        busy = self._turn is not None and not self._turn.done()
        return busy or asyncio.get_running_loop().time() < self._speaking_until

    def _on_segment(self, segment: np.ndarray) -> None:
        if segment.size < int(MIN_SEGMENT_S * PHONE_IN_RATE):
            return
        if self._bot_active():
            # Most likely the robot's own voice coming back. Real interruptions were handled above.
            log.debug("Ignored %.1f s of sound while the robot was talking", segment.size / PHONE_IN_RATE)
            return
        self._turn = asyncio.create_task(self._reply_to(segment))

    def interrupt(self) -> None:
        if self._turn is not None and not self._turn.done():
            self._turn.cancel()
        self._speaking_until = 0.0
        self._speech_windows = 0
        self.events.interrupted()

    def say(self, tagged_text: str) -> None:
        """Speak a fixed line, for example the greeting."""
        if self._bot_active():
            return
        self._turn = asyncio.create_task(self._say(tagged_text))

    async def close(self) -> None:
        self._closed = True
        if self._turn is not None and not self._turn.done():
            self._turn.cancel()
            await asyncio.gather(self._turn, return_exceptions=True)

    # ------------------------------------------------------------------ one reply

    async def _say(self, tagged_text: str) -> None:
        tag, text = tools.split_emotion_tag(tagged_text)
        if tag:
            self.run_tool("play_emotion", {"emotion": tag})
        spoken = tools.strip_tags(text)
        self.events.bot_text(spoken)
        await self._speak(spoken)
        self.events.turn_complete()

    async def _reply_to(self, segment: np.ndarray) -> None:
        loop = asyncio.get_running_loop()
        try:
            text = await loop.run_in_executor(self.executor, self.models.transcribe, segment)
        except Exception:
            log.exception("Speech recognition failed")
            return
        if len(text) < 2 or not re.search(r"\w", text):
            return
        log.info("Heard: %s", text)
        self.events.user_text(text)
        for name, args in tools.commands_from_text(text):
            self.run_tool(name, args)

        self._history.append({"role": "user", "content": text})
        spoken_parts: List[str] = []
        try:
            first = True
            async for sentence in self._llm_sentences():
                if first:
                    first = False
                    tag, sentence = tools.split_emotion_tag(sentence)
                    if tag:
                        self.run_tool("play_emotion", {"emotion": tag})
                spoken = tools.strip_tags(sentence)
                if not spoken:
                    continue
                self.events.bot_text(spoken + " ")
                spoken_parts.append(spoken)
                await self._speak(spoken)
        except LlmUnavailable as e:
            log.warning("%s", e)
            self.events.error(str(e))
            line = "My offline brain is not running yet."
            self.events.bot_text(line)
            spoken_parts.append(line)
            await self._speak(line)
        finally:
            if spoken_parts:
                self._history.append({"role": "assistant", "content": " ".join(spoken_parts)})
            self._history = self._history[-12:]
        self.events.turn_complete()

    async def _speak(self, text: str) -> None:
        if not text:
            return
        loop = asyncio.get_running_loop()
        audio, rate = await loop.run_in_executor(self.executor, self.models.synthesize, text)
        pcm = float_to_pcm16(resample(audio, rate, PHONE_OUT_RATE))
        start = max(self._speaking_until, loop.time() + self._latency_s)
        self._speaking_until = start + len(pcm) / 2.0 / PHONE_OUT_RATE
        for piece in chunks(pcm, CHUNK_BYTES):
            self.events.bot_audio(piece)

    async def _llm_sentences(self) -> AsyncIterator[str]:
        body = {
            "messages": [{"role": "system", "content": tools.OFFLINE_SYSTEM_PROMPT}] + self._history,
            "stream": True,
            "max_tokens": self.cfg.llm_max_tokens,
            "temperature": self.cfg.llm_temperature,
            "cache_prompt": True,
        }
        url = self.cfg.llm_url.rstrip("/") + "/v1/chat/completions"
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=3, sock_read=30)
        buffer = ""
        try:
            async with self.http.post(url, json=body, timeout=timeout) as resp:
                if resp.status != 200:
                    detail = (await resp.text())[:200]
                    raise LlmUnavailable(f"llama-server answered HTTP {resp.status}: {detail}")
                async for raw in resp.content:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except ValueError:
                        continue
                    choices = chunk.get("choices") or [{}]
                    delta = (choices[0].get("delta") or {}).get("content") or ""
                    if not delta:
                        continue
                    buffer += delta
                    while True:
                        cut = sentence_cut(buffer)
                        if cut < 0:
                            break
                        sentence, buffer = buffer[:cut].strip(), buffer[cut:]
                        if sentence:
                            yield sentence
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as e:
            if not buffer:
                raise LlmUnavailable(f"Cannot reach llama-server at {self.cfg.llm_url}: {e}") from None
            log.warning("llama-server stream ended early: %s", e)
        if buffer.strip():
            yield buffer.strip()
