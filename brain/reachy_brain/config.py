"""Settings for the Reachy X5 brain.

Read from a ``brain.env`` file (``KEY=value`` lines, ``#`` comments) and then from the
environment, so ``GEMINI_API_KEY=... python -m reachy_brain`` also works.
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
    # --- Online brain (Gemini Live) ---
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.1-flash-live-preview"
    gemini_voice: str = "Puck"
    gemini_silence_ms: int = 500
    gemini_ws_url: str = ""  # only for testing; empty = Google's Live API endpoint

    # --- Which brain: auto (online, offline when there is no internet), online, offline ---
    brain_mode: str = "auto"

    # --- Phone link (the phone is the robot's mic and speaker) ---
    listen_host: str = "0.0.0.0"
    listen_port: int = 8765
    phone_token: str = ""  # if set, the app must send the same token

    # --- Robot body (Pollen's Reachy Mini daemon on this board) ---
    daemon_url: str = "http://127.0.0.1:8000"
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
    offline_threads: int = 2
    offline_silence_ms: int = 500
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

    # --- Internet check for switching back to online ---
    net_check_host: str = "generativelanguage.googleapis.com"
    net_check_seconds: int = 20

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
            if f.name in ("gemini_api_key", "phone_token"):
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
    return config
