#!/bin/bash
# Puts your Groq API key into brain.env without showing it on screen or saving it in the
# shell history. Run on the RDK X5, in the brain folder:  bash scripts/set_groq_key.sh
set -euo pipefail
BASE="${REACHY_BASE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
ENV_FILE="$BASE/brain/brain.env"
[ -f "$ENV_FILE" ] || { echo "Not found: $ENV_FILE"; exit 1; }

read -rsp "Paste your Groq API key (it will not show), then press Enter: " KEY
echo
KEY="$(printf '%s' "$KEY" | tr -d '[:space:]')"
if [ -z "$KEY" ]; then
  echo "No key entered. Nothing changed."; exit 1
fi
case "$KEY" in
  gsk_*) ;;
  *) echo "That does not look like a Groq key (they start with gsk_). Nothing changed."; exit 1 ;;
esac

GROQ_KEY="$KEY" python3 - "$ENV_FILE" <<'PYEOF'
import os, re, sys
path = sys.argv[1]
key = os.environ["GROQ_KEY"]
lines = open(path, encoding="utf-8").read().splitlines()
pattern = re.compile(r"^\s*(export\s+)?GROQ_API_KEY=")
done = False
for i, line in enumerate(lines):
    if pattern.match(line):
        lines[i] = "GROQ_API_KEY=" + key
        done = True
if not done:
    lines.append("GROQ_API_KEY=" + key)
with open(path, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
PYEOF
unset KEY
chmod 600 "$ENV_FILE"
echo "Saved. The key is in brain.env only (shown as (set) by --check)."
echo "Restart the brain:  sudo systemctl restart reachy-brain"
