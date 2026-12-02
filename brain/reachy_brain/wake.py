"""The "Hey Reachy" wake word: a small offline keyword spotter (sherpa-onnx, 3.3M-parameter zipformer).

While the robot waits for its name, the phone's microphone goes only to this spotter, never to the
online or offline brain. When the spotter hears the wake phrase, the brain wakes up.

The spotter runs in its own thread, so the brain's event loop never waits for it.
"""

from __future__ import annotations

import logging
import queue
import threading
from pathlib import Path
from typing import Any, Callable, List, Optional

from .audio import PHONE_IN_RATE, pcm16_to_float
from .config import Config

log = logging.getLogger("reachy_brain.wake")

# "HEY REACHY" in the model's BPE pieces, for boards without the sentencepiece package.
BUILTIN_TOKENS = {"HEY REACHY": "▁HE Y ▁RE A CH Y"}
KEYWORDS_FILE = "reachy_keywords.txt"
_RESET = b""


class WakeWord:
    def __init__(self, cfg: Config, on_wake: Callable[[str], None]) -> None:
        self.cfg = cfg
        self.on_wake = on_wake  # called from the spotter thread
        self.ready = False
        self.error = ""
        self._spotter: Any = None
        self._queue: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=250)  # about 10 s of audio
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ files

    @property
    def model_dir(self) -> Path:
        return self.cfg.model_file(self.cfg.wake_model_dir)

    def _model_files(self) -> List[Path]:
        d = self.model_dir
        stem = "epoch-12-avg-2-chunk-16-left-64.int8.onnx"
        return [d / "tokens.txt", d / f"encoder-{stem}", d / f"decoder-{stem}", d / f"joiner-{stem}"]

    def missing_files(self) -> List[str]:
        return [str(p) for p in self._model_files() if not p.exists()]

    def keyword_tokens(self) -> str:
        """The wake phrase as the model's BPE pieces."""
        phrase = " ".join(self.cfg.wake_phrase.upper().split())
        try:
            import sentencepiece  # optional
            sp = sentencepiece.SentencePieceProcessor(model_file=str(self.model_dir / "bpe.model"))
            return " ".join(sp.encode(phrase, out_type=str))
        except ImportError:
            if phrase in BUILTIN_TOKENS:
                return BUILTIN_TOKENS[phrase]
            raise RuntimeError(f"To use the wake phrase {self.cfg.wake_phrase!r}, install sentencepiece "
                               "in the brain's venv (venv/bin/pip install sentencepiece)") from None

    # ------------------------------------------------------------------ start and stop

    def load(self) -> None:
        """Load the model and start the spotter thread. Raises on failure (the reason is in .error)."""
        try:
            missing = self.missing_files()
            if missing:
                raise RuntimeError("Wake word model missing: " + ", ".join(missing))
            import sherpa_onnx

            label = "@" + "_".join(self.cfg.wake_phrase.upper().split())
            keywords = self.model_dir / KEYWORDS_FILE
            keywords.write_text(f"{self.keyword_tokens()} {label}\n", encoding="utf-8")
            tokens, encoder, decoder, joiner = (str(p) for p in self._model_files())
            self._spotter = sherpa_onnx.KeywordSpotter(
                tokens=tokens, encoder=encoder, decoder=decoder, joiner=joiner,
                keywords_file=str(keywords), num_threads=1, sample_rate=PHONE_IN_RATE,
                keywords_score=float(self.cfg.wake_score),
                keywords_threshold=float(self.cfg.wake_threshold))
        except Exception as e:
            self.error = str(e)
            raise
        self._thread = threading.Thread(target=self._run, name="wake-word", daemon=True)
        self._thread.start()
        self.ready = True
        self.error = ""
        log.info("Wake word ready: say %r (score %.2f, threshold %.2f)", self.cfg.wake_phrase,
                 self.cfg.wake_score, self.cfg.wake_threshold)

    def close(self) -> None:
        self.ready = False
        self._put(None)

    # ------------------------------------------------------------------ audio

    def feed(self, pcm16: bytes) -> None:
        """Microphone audio (16 kHz PCM16) while the robot is waiting for its name."""
        if self.ready and pcm16:
            self._put(pcm16)

    def reset(self) -> None:
        """Forget audio heard so far (called each time the robot starts waiting again)."""
        if self.ready:
            while True:  # old audio is not worth spotting any more
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
            self._put(_RESET)

    def _put(self, item: Optional[bytes]) -> None:
        try:
            self._queue.put_nowait(item)
        except queue.Full:  # the spotter fell behind: drop the oldest audio
            try:
                self._queue.get_nowait()
                self._queue.put_nowait(item)
            except (queue.Empty, queue.Full):
                pass

    def _run(self) -> None:
        spotter = self._spotter
        stream = spotter.create_stream()
        while True:
            item = self._queue.get()
            if item is None:
                return
            if item == _RESET:
                stream = spotter.create_stream()
                continue
            try:
                stream.accept_waveform(PHONE_IN_RATE, pcm16_to_float(item))
                while spotter.is_ready(stream):
                    spotter.decode_stream(stream)
                    result = spotter.get_result(stream)
                    if result:
                        spotter.reset_stream(stream)
                        log.info("Wake word heard (%s)", result)
                        self.on_wake(str(result))
            except Exception:
                log.exception("The wake word spotter failed; it will start again with fresh audio")
                stream = spotter.create_stream()
