#!/usr/bin/env bash
set -euo pipefail

# Capture and cleanup require the Linux kernel (including WSL), not native
# Windows shells. Refuse before touching storage or starting any subprocess.
if [[ "$(uname -s)" != Linux ]]; then
    printf '%s\n' 'Live capture scripts require Linux/WSL; native Windows is unsupported' >&2
    exit 1
fi

# Wait for the next native PS5 live, archive it at the best available quality,
# then collect and rank local Shorts evidence for editorial review. The
# post-capture command performs no YouTube write and intentionally does not
# attach a possibly stale research snapshot.
LIVE_CHANNEL_URL="${LIVE_CHANNEL_URL:?Please set LIVE_CHANNEL_URL environment variable}"
CAPTURE_ROOT="storage/live_capture"
mkdir -p "$CAPTURE_ROOT"

shorts_python="${LIVE_SHORTS_PYTHON:-python3}"
if [[ -z "${LIVE_SHORTS_PYTHON:-}" ]] &&
   ! "$shorts_python" -c 'import click, structlog, yaml' >/dev/null 2>&1 &&
   command -v python3.14 >/dev/null 2>&1; then
  shorts_python=python3.14
fi
printf -v shorts_python_quoted '%q' "$shorts_python"

yt-dlp \
  --no-cookies \
  --no-cookies-from-browser \
  --js-runtimes node \
  --wait-for-video 30 \
  --live-from-start \
  --concurrent-fragments 1 \
  --fragment-retries infinite \
  --retry-sleep fragment:2 \
  --format "bestvideo+bestaudio/best" \
  --merge-output-format mp4 \
  --write-info-json \
  --newline \
  --exec "after_move:$shorts_python_quoted -m src.interfaces.cli.main live-shorts collect %(id)q %(filepath)q" \
  --output "$CAPTURE_ROOT/%(id)s/source.%(ext)s" \
  "$LIVE_CHANNEL_URL"
