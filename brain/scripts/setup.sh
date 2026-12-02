#!/usr/bin/env bash
# Install the brain's Python environment on the RDK X5 (Ubuntu 22.04, Python 3.10).
# Run from the brain folder:  bash scripts/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== System packages"
sudo apt-get update
sudo apt-get install -y python3-venv python3-pip curl bzip2

echo "== Python environment (./venv)"
if [ ! -d venv ]; then
  python3 -m venv venv
fi
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt -r requirements-offline.txt

if [ ! -f brain.env ]; then
  cp brain.env.example brain.env
  chmod 600 brain.env
  echo "== Created brain.env: add your GEMINI_API_KEY and a PHONE_TOKEN to it"
fi

venv/bin/python -m reachy_brain --check
echo
echo "Done. Next: bash scripts/download_offline_models.sh  and  bash scripts/install_llama_cpp.sh"
