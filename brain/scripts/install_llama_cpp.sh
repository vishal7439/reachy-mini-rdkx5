#!/usr/bin/env bash
# Build llama.cpp's llama-server on the RDK X5 (CPU only). Takes about 10 to 20 minutes.
# Run:  bash scripts/install_llama_cpp.sh      (installs to ~/llama.cpp)
# It builds the version tested on the robot. For the newest one: LLAMA_COMMIT=master bash scripts/install_llama_cpp.sh
set -euo pipefail
LLAMA_COMMIT="${LLAMA_COMMIT:-e5cd6e34ba1070a3e39c49d2388d7f188ef4fe35}"   # 1 December 2026
BRAIN_DIR="$(cd "$(dirname "$0")/.." && pwd)"

sudo apt-get update
sudo apt-get install -y git cmake build-essential

mkdir -p "$HOME/llama.cpp"
cd "$HOME/llama.cpp"
[ -d .git ] || git init -q
git fetch --depth 1 https://github.com/ggml-org/llama.cpp "$LLAMA_COMMIT"
git checkout -q FETCH_HEAD
cmake -B build -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF
# 4 parallel jobs: more can run the 4 GB board out of memory while compiling.
cmake --build build --config Release -j 4 --target llama-server

echo
echo "Built: $HOME/llama.cpp/build/bin/llama-server"
echo "Try it:"
echo "  ~/llama.cpp/build/bin/llama-server -m $BRAIN_DIR/models/Qwen2.5-3B-Instruct-Q4_0.gguf --host 127.0.0.1 --port 8080 -c 2048 -b 256 -ub 256 -t 8 -np 1"
