#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

mkdir -p input work checkpoints output logs credentials config

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

# Check system ffmpeg/ffprobe; install via apt only if available and authorized
if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  if command -v sudo >/dev/null 2>&1 && sudo -n true >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y ffmpeg
  else
    echo "Note: system ffmpeg/ffprobe not installed and passwordless sudo unavailable; using bundled PyAV (av) and imageio-ffmpeg."
  fi
fi

# Extract authoritative PETRa guide
if [ -f "PETRa_Multilingual_Guide_v2.docx" ]; then
  .venv/bin/python -m petra.guide --extract
fi

# Initialize config/project.json from example if not present
if [ ! -f "config/project.json" ] && [ -f "config/project.example.json" ]; then
  cp config/project.example.json config/project.json
  echo "Created config/project.json from config/project.example.json"
fi

echo "Setup complete. Activate with: source .venv/bin/activate"
