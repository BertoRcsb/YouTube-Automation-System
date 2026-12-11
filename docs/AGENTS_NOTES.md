# Agent Notes: Channel Operations Context

> **Canal de referência.** Estas notas são do canal Berto RCSB Plays | J4CKASS, onde o
> sistema nasceu. Para o seu canal, siga `docs/COMECE_AQUI.md` e `AGENTS.md`.

**Last Updated**: 2026-10-30 (Session handoff document)
**Channel**: BertoRCSBPlays (UC6nfEaEIdeBvJzt_jTfE0Dw)

## Critical Operational Context

### YouTube Quota Management

The system uses **4 separate Google Cloud OAuth credentials** to multiply the daily YouTube Data API quota from 10,000 units (limit) to 40,000 units total:

| Credential Set | Env Variable | Secrets in Keyring |
|---|---|---|
| Default (original) | (none) | `YT_REFRESH_TOKEN`, `YT_CLIENT_ID`, `YT_CLIENT_SECRET` |
| Set 2 | `YOUTUBE_CREDENTIAL_SET=2` | `YT_REFRESH_TOKEN_2`, `YT_CLIENT_ID_2`, `YT_CLIENT_SECRET_2` |
| Set 3 | `YOUTUBE_CREDENTIAL_SET=3` | `YT_REFRESH_TOKEN_3`, `YT_CLIENT_ID_3`, `YT_CLIENT_SECRET_3` |
| Set 4 | `YOUTUBE_CREDENTIAL_SET=4` | `YT_REFRESH_TOKEN_4`, `YT_CLIENT_ID_4`, `YT_CLIENT_SECRET_4` |

**Before bulk operations**: Test each credential with `inspect-video` to find one with remaining quota. Usage:

```bash
YOUTUBE_CREDENTIAL_SET=3 python3 -m src.interfaces.cli.main inspect-video <video_id>
```

Implementation: `src/infrastructure/youtube/youtube_oauth.py`

### Known Bugs & Fixes

**defaultAudioLanguage Silent Zeroing (FIXED)**
- `videos.update(part="snippet", ...)` without including `defaultAudioLanguage` causes YouTube to zero that field
- Status: 227/227 videos corrected to `pt-BR` (script: `fix_audio_language.py`)
- **Rule**: Always GET full snippet first, mutate only target fields, re-send entire object
- Never construct a snippet from scratch with just the fields you want to change

**Thumbnail dHash False Failures (Benign)**
- `thumbnail apply --yes` re-reads thumbnail immediately after upload to verify via dHash
- 9/14 recent uploads reported "FAIL" with distance >100 (threshold: 48)
- **Root cause**: YouTube CDN serving stale image in verification window (5-10s lag)
- **Action**: If this happens again, wait 10-15s and re-fetch URL before concluding failure
- **Visual verification confirmed**: All 14 thumbnails were actually correct on YouTube

### Recent Session Summary (2026-10-30)

**Live Optimization**: 1 video (ZTb7kEpEO28)
- Title, description, 13 chapters, tags, thumbnail applied and verified

**Channel Metadata**: 223 of 227 videos updated
- 4 videos pending title update (awaiting Ronan to end "Test and Compare" experiments in Studio)
- Description + tags already corrected for all 227
- Default language fixed to pt-BR for all 227

**Channel Structure**: 7 sections created/updated
- "Completados", "Arma Reforger PS5" (110 items), "Lives completas" (74), "Shorts" (50), "Battlefield 6" (23), "Popular uploads"

**Thumbnails**: 14/14 applied and verified
- Manually generated via Codex/ChatGPT (style: NVG quad-tube, brush font, PS5/ARMA logos, J4CKASS banner)
- Variant "levantado" (raised) chosen for all

**Shorts**: 3 rendered, not yet published
- Source: live `W1bMkC5y3t0` (929 views)
- Files: `clip_00_radio_combate.mp4`, `clip_01_resgate.mp4`, `clip_02_caos.mp4` (1080x1920, 60s, audio included)
- Waiting: Studio configuration of "Related video" before publishing

**Comments**: 46 total actions
- 52 owner comments identified for pinning (manual, via Studio)
- 34 seed comments posted (varied text per video, no copy-paste)
- 12 replies to viewer comments

**Deleted**: 2 broken uploads
- `lPB5KqQcgJI`, `9DvXGOlIQwQ` (0 views, filename as title)
- Full backup: 2.3GB in `storage/working/channel_audit/deleted_backup/` (arquivo removido)

### Live Schedule Change

**Previous**: ~22h30 BRT
**Current**: 21h BRT daily (PS5 native broadcast, no API scheduling possible)
- Updated in channel description
- Updated in `config/knowledge/series_templates.yaml`

### Data Files for Reference

All session artifacts are untracked (`.gitignore`), stored in `storage/working/channel_audit/` (arquivo removido):

- `SESSION_2026-10-30_HANDOFF.md` — Full technical handoff (this doc summarizes it)
- `videos.json` — Complete 494-video inventory with metrics
- `review_full.json` — Before/after metadata for 227 videos
- `apply_progress.json` — Idempotent application progress tracker (arquivo removido)
- `comments_audit.json` — All channel comments (comprehensive audit)
- `pin_checklist.csv` — 52 owner comments to pin (Ronan, manual)
- `studio_checklist.md` — Remaining manual tasks (end screens, cards, trim, etc.)

### Manual Tasks Pending (Ronan, in Studio)

1. End 4 "Test and Compare" experiments → signal to apply pending titles
2. Pin 52 owner comments (sorted by views)
3. Add end screens + cards to top watch-time videos
4. Trim wait screen from live replays before publishing
5. Configure "Related video" on 3 new Shorts + old ones
6. Reactivate comments on 23 legacy videos (low priority)
7. Update channel trailer (replace 2h35 replay with 60-90s clip)

### Important Notes for Agents

- **Pasta removida**: a pasta `storage/working/channel_audit/` não existe mais; confira `storage/channel_inventory/covers.json` e os experimentos em `storage/learning/seo_packaging.json` (spec 017)
- **YouTubeMaxOptimizer**: Required before any real YouTube metadata changes (see AGENTS.md)
- **Dry-run always**: Unless explicitly authorized, use `--dry-run` flag
- **Never copy-paste**: Seed comments, pins, descriptions must be varied per video
- **Wait for signals**: Ronan must end the Studio tests before applying pending titles
- **Shorts editorial**: See `storage/live_capture/SHORTS_EDITORIAL_STANDARD.md` + `config/knowledge/shorts_editorial.yaml`

### Development Environment Check

Before any session, run:

```bash
which python3   # Should be system Python, not venv (Poetry venv is broken — missing deps)
python3 -c "import click, googleapiclient, keyring; print('deps OK')"

# Test each credential
for set in "" 2 3 4; do
  env_prefix=""; [ -n "$set" ] && env_prefix="YOUTUBE_CREDENTIAL_SET=$set"
  eval "$env_prefix timeout 20 python3 -m src.interfaces.cli.main inspect-video ZTb7kEpEO28" 2>&1 | grep -q quotaExceeded \
    && echo "credencial ${set:-padrão}: ESGOTADA" || echo "credencial ${set:-padrão}: OK"
done
```

Credentials persist in the OS keyring configured by `PYTHON_KEYRING_BACKEND` (see `.env.example`); they never leave the local machine.
