#!/usr/bin/env bash
# Download the offline brain's models into ./models (about 2.6 GB in total).
#   - Silero VAD          (finds when you speak)
#   - SenseVoice int8     (speech recognition: English, Chinese, Japanese, Korean, Cantonese)
#   - Piper lessac voice  (the robot's offline voice)
#   - Qwen2.5-0.5B Q4_0   (a small, fast language model, for quick tests)
#   - Qwen2.5-3B Q4_0     (the language model llama-server.service uses, 1.9 GB)
# Run from the brain folder:  bash scripts/download_offline_models.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p models
cd models

SHERPA=https://github.com/k2-fsa/sherpa-onnx/releases/download

fetch() {  # fetch <url> <file>
  if [ -s "$2" ]; then echo "  already have $2"; return 0; fi
  echo "  downloading $2"
  curl -fL --retry 3 -o "$2.part" "$1" && mv "$2.part" "$2"
}

unpack() {  # unpack <archive> <folder it creates>
  if [ -d "$2" ]; then echo "  already unpacked $2"; return 0; fi
  tar xjf "$1"
}

echo "== Voice activity detection"
fetch "$SHERPA/asr-models/silero_vad.onnx" silero_vad.onnx

echo "== Speech recognition (SenseVoice)"
SV=sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17
fetch "$SHERPA/asr-models/$SV.tar.bz2" "$SV.tar.bz2"
unpack "$SV.tar.bz2" "$SV"

echo "== Offline voice (Piper, en_US lessac medium)"
VOICE=vits-piper-en_US-lessac-medium
fetch "$SHERPA/tts-models/$VOICE.tar.bz2" "$VOICE.tar.bz2"
unpack "$VOICE.tar.bz2" "$VOICE"

echo "== Language model (Qwen2.5-0.5B-Instruct, Q4_0)"
GGUF=Qwen2.5-0.5B-Instruct-Q4_0.gguf
if [ ! -s "$GGUF" ]; then
  # The file D-Robotics uses in its own RDK X5 llama.cpp demo; then a mirror; then Qwen's repo.
  fetch "https://huggingface.co/D-Robotics/InternVL2_5-1B-GGUF-BPU/resolve/main/$GGUF" "$GGUF" ||
  fetch "https://hf-mirror.com/D-Robotics/InternVL2_5-1B-GGUF-BPU/resolve/main/$GGUF" "$GGUF" ||
  fetch "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_0.gguf" "$GGUF" ||
  echo "  Could not download $GGUF. Put any small instruct GGUF model in models/ by hand (see README)."
  rm -f "$GGUF.part"
else
  echo "  already have $GGUF"
fi

echo "== Language model used by llama-server.service (Qwen2.5-3B-Instruct, Q4_0, 1.9 GB)"
GGUF3=Qwen2.5-3B-Instruct-Q4_0.gguf
if [ ! -s "$GGUF3" ]; then
  fetch "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_0.gguf" "$GGUF3" ||
  echo "  Could not download $GGUF3. Run this script again later; it continues where it stopped."
  rm -f "$GGUF3.part"
else
  echo "  already have $GGUF3"
fi

echo
echo "Models in $(pwd):"
du -sh silero_vad.onnx "$SV" "$VOICE" "$GGUF" "$GGUF3" 2>/dev/null || true
echo "You can delete the .tar.bz2 files to save space."
