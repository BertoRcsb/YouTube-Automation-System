"""Spec 021: put the site and Instagram block in every existing video description.

Writes nothing by itself. For each video it reads the current description, calls the official
orders `preparar otimização do vídeo --so-links` and `aplicar otimização do vídeo`,
which carry the OrderLedger, snapshot, readback and rollback. Progress is kept in
storage/working/links_backfill/progress.json, so a run can stop (quota) and resume.

Usage: .venv/bin/python scripts/backfill_links_block.py [--limit N] [--ids ID,ID] [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.application.services.channel_links import ensure_links_block, has_links  # noqa: E402
from src.interfaces.cli.daily_commands import _read_client  # noqa: E402

PROGRESS = ROOT / "storage/working/links_backfill/progress.json"
PY = str(ROOT / ".venv/bin/python")
QUOTA_WORDS = ("quota", "rateLimit", "dailyLimitExceeded")


def _load() -> dict:
    return json.loads(PROGRESS.read_text(encoding="utf-8")) if PROGRESS.is_file() else {}


def _save(data: dict) -> None:
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _cli(phrase: str, *extra: str) -> tuple[int, str]:
    run = subprocess.run(
        [PY, "-m", "src.interfaces.cli.main", "daily", phrase, *extra],
        cwd=ROOT, capture_output=True, text=True, timeout=900,
    )
    return run.returncode, (run.stdout + run.stderr)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    inventory = json.loads((ROOT / "storage/channel_inventory/videos.json").read_text(encoding="utf-8"))
    wanted = [i for i in args.ids.split(",") if i] or [v["id"] for v in
              sorted(inventory, key=lambda v: -int(v.get("views_total") or 0))]
    progress = _load()
    client = asyncio.run(_read_client())
    done_now = 0
    for video_id in wanted:
        if progress.get(video_id, {}).get("status") == "VERIFIED":
            continue
        if args.limit and done_now >= args.limit:
            break
        details = asyncio.run(client.get_video_details(video_id))
        description = str(details.get("description") or "")
        if has_links(description):
            progress[video_id] = {"status": "VERIFIED", "note": "já tinha o bloco"}
            _save(progress)
            continue
        new_description = ensure_links_block(description)
        if args.dry_run:
            print(video_id, "->", len(new_description.encode()), "bytes")
            done_now += 1
            continue
        code, out = _cli(f"preparar otimização do vídeo {video_id}", "--so-links")
        if code != 0:
            progress[video_id] = {"status": "PREPARE_FAILED", "output": out[-600:]}
            _save(progress)
            print(video_id, "PREPARE_FAILED", out[-300:])
            continue
        code, out = _cli(f"aplicar otimização do vídeo {video_id}")
        low = out.lower()
        if code != 0 or "verified" not in low and "applied" not in low:
            progress[video_id] = {"status": "APPLY_FAILED", "output": out[-600:]}
            _save(progress)
            print(video_id, "APPLY_FAILED", out[-300:])
            if any(word.lower() in low for word in QUOTA_WORDS):
                print("Cota esgotada: pare e retome amanhã.")
                return 3
            continue
        progress[video_id] = {"status": "VERIFIED", "output": out[-200:]}
        _save(progress)
        done_now += 1
        print(video_id, "OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
