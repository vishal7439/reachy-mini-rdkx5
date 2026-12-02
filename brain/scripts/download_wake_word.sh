#!/usr/bin/env bash
# Download the "Hey Reachy" wake word model into ./models (17 MB download, 20 MB unpacked).
#   sherpa-onnx keyword spotter, zipformer trained on GigaSpeech (3.3M parameters, Apache-2.0).
# Run from the brain folder:  bash scripts/download_wake_word.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p models
cd models

KWS=sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01
SHA256=f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a

if [ -d "$KWS" ] && [ -s "$KWS/encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx" ]; then
  echo "Already have $KWS"
  exit 0
fi
if [ ! -s "$KWS.tar.bz2" ]; then
  echo "Downloading $KWS"
  curl -fL --retry 3 --progress-bar -o "$KWS.tar.bz2.part" \
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/$KWS.tar.bz2"
  mv "$KWS.tar.bz2.part" "$KWS.tar.bz2"
fi
echo "$SHA256  $KWS.tar.bz2" | sha256sum -c -
tar xjf "$KWS.tar.bz2"
rm -f "$KWS.tar.bz2"
du -sh "$KWS"
echo "Wake word model ready."
