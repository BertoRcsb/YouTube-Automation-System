#!/usr/bin/env bash
set -euo pipefail

# Wait for the next native PS5 live, archive it at the best available quality
# up to 1080p, then initialize the local evidence-gated Shorts workspace. The
# post-capture command performs no YouTube write and intentionally does not
# attach a possibly stale research snapshot.
LIVE_CHANNEL_URL="${LIVE_CHANNEL_URL:?Please set LIVE_CHANNEL_URL environment variable}"
CAPTURE_ROOT="storage/live_capture"
mkdir -p "$CAPTURE_ROOT"

yt-dlp \
  --no-cookies \
  --no-cookies-from-browser \
  --js-runtimes node \
  --wait-for-video 30 \
  --live-from-start \
  --concurrent-fragments 1 \
  --fragment-retries infinite \
  --retry-sleep fragment:2 \
  --format "bestvideo[height<=1080][fps>=50]+bestaudio/bestvideo[height<=1080]+bestaudio/best[height<=1080]" \
  --merge-output-format mp4 \
  --write-info-json \
  --newline \
  --exec 'after_move:python3 -m src.interfaces.cli.main live-shorts prepare %(id)q %(filepath)q' \
  --output "$CAPTURE_ROOT/%(id)s/source.%(ext)s" \
  "$LIVE_CHANNEL_URL"
# TODO: replace 'live-shorts prepare' with 'live-graph run' when Fase 3 lands
