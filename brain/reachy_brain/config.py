"""Settings for the Reachy X5 brain.

Read from a ``brain.env`` file (``KEY=value`` lines, ``#`` comments) and then from the
environment, so ``GROQ_API_KEY=... python -m reachy_brain`` also works.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Dict, Optional

TRUE_WORDS = {"1", "true", "yes", "on"}
FALSE_WORDS = {"0", "false", "no", "off"}


@dataclass
class Config:
    # --- Online brain (Groq, since 0.3; Gemini was removed in 0.3.1): Groq writes the replies;
    #     the robot hears with SenseVoice and speaks with Piper, like the offline brain ---
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    groq_url: str = "https://api.groq.com/openai/v1"
    groq_max_tokens: int = 512   # includes the model's hidden reasoning on gpt-oss models
    groq_reasoning_effort: str = "low"
    groq_temperature: float = 0.7

    # --- Which brain: auto (online, offline when there is no internet), online, offline ---
    brain_mode: str = "auto"

    # --- Phone link (the phone is the robot's mic and speaker) ---
    listen_host: str = "0.0.0.0"
    listen_port: int = 8765
    phone_token: str = ""  # if set, the app must send the same token

    # --- 0.4: the AI moves the robot, the robot moves like it is alive, and voice styles ---
    ai_moves: bool = True          # Groq and the local Qwen may use move tags ([look:left], [dance] ...)
    alive: bool = True             # breathing, listening, thinking and reacting while talking
    alive_size: float = 1.0        # 0.5: how big those movements are (0.3 small ... 1.5 big)
    wake_on_talk: bool = True      # 0.5: talking to the robot switches its servos on when they are off
    voice_style: str = "normal"    # normal, small, cute, gentle or playful

    # --- Robot body (Pollen's Reachy Mini daemon on this board) ---
    daemon_url: str = "http://127.0.0.1:8100"
    wake_on_connect: bool = True
    sway: bool = True
    sway_latency_ms: int = 150

    # --- Offline brain ---
    models_dir: str = "models"
    vad_model: str = "silero_vad.onnx"
    asr_model_dir: str = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
    asr_language: str = "en"
    tts_model_dir: str = "vits-piper-en_US-lessac-medium"
    tts_speed: float = 1.0
    offline_threads: int = 4      # 0.3.1: 4 (was 2); the local Qwen is idle while Groq answers
    offline_silence_ms: int = 350  # 0.3.1: 350 (was 500); the pause that ends what you say
    fast_start: bool = True        # 0.3.1: start speaking at the first comma, not the first full stop
    offline_barge_in: bool = True
    offline_preload: bool = True
    llm_url: str = "http://127.0.0.1:8080"
    llm_max_tokens: int = 80
    llm_temperature: float = 0.7

    # --- Wake word: the robot only listens after it hears its name (offline keyword spotter) ---
    wake_word: bool = False
    wake_phrase: str = "Hey Reachy"
    wake_model_dir: str = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
    wake_score: float = 2.0       # higher: hears the phrase more easily, but wakes by mistake more
    wake_threshold: float = 0.15  # lower: the same
    wake_timeout_s: int = 20      # quiet seconds before it waits for its name again
    wake_beep: bool = True
    wake_antennas: bool = True    # antennas rest while waiting, and go up when woken
    antenna_rest_deg: float = 35.0

    log_level: str = "INFO"

    # Folder of the config file; relative paths (models_dir) are resolved against it.
    base_dir: str = "."

    @property
    def models_path(self) -> Path:
        path = Path(self.models_dir).expanduser()
        return path if path.is_absolute() else Path(self.base_dir) / path

    def model_file(self, name: str) -> Path:
        return self.models_path / name

    def summary(self) -> str:
        """Readable settings, with the secrets hidden."""
        lines = []
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name in ("groq_api_key", "phone_token"):
                value = "(set)" if value else "(empty)"
            lines.append(f"  {f.name.upper()} = {value}")
        return "\n".join(lines)


def parse_env_file(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            comment = value.find(" #")
            if comment >= 0:
                value = value[:comment].rstrip()
        values[key.strip().upper()] = value
    return values


def _convert(raw: str, default: object) -> object:
    if isinstance(default, bool):
        word = raw.strip().lower()
        if word in TRUE_WORDS:
            return True
        if word in FALSE_WORDS:
            return False
        raise ValueError(f"expected on/off, got {raw!r}")
    if isinstance(default, int):
        return int(raw.strip())
    if isinstance(default, float):
        return float(raw.strip())
    return raw


def load_config(path: Optional[Path]) -> Config:
    values: Dict[str, str] = {}
    base_dir = Path.cwd()
    if path is not None:
        values.update(parse_env_file(path))
        base_dir = path.resolve().parent
    # The environment wins over the file.
    for f in fields(Config):
        env_value = os.environ.get(f.name.upper())
        if env_value is not None:
            values[f.name.upper()] = env_value

    config = Config(base_dir=str(base_dir))
    for f in fields(Config):
        key = f.name.upper()
        if key in values and f.name != "base_dir":
            default = getattr(config, f.name)
            try:
                setattr(config, f.name, _convert(values[key], default))
            except ValueError as e:
                raise SystemExit(f"Bad value for {key} in the config: {e}") from None

    config.brain_mode = config.brain_mode.strip().lower()
    if config.brain_mode not in ("auto", "online", "offline"):
        raise SystemExit("BRAIN_MODE must be auto, online or offline")
    config.groq_reasoning_effort = config.groq_reasoning_effort.strip().lower()
    config.voice_style = config.voice_style.strip().lower()
    from .voices import STYLES  # local import: voices needs numpy, the rest of config does not
    if config.voice_style not in STYLES:
        raise SystemExit("VOICE_STYLE must be one of: " + ", ".join(STYLES))
    config.alive_size = max(0.3, min(1.5, config.alive_size))
    return config
