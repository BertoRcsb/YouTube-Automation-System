# AI Handoff — YouTube Automation System

Updated: 2026-08-31

## Production contract

- Channel: `BertoRCSBPlays`; production must validate the authenticated channel
  against `YOUTUBE_EXPECTED_CHANNEL_ID`.
- Requested final privacy defaults to `public`.
- `publish-local` is preparation only and must stop at `READY_FOR_REVIEW`.
- Automatic approval is disabled. A human reviews the report and runs
  `approve-run`; remote work occurs only through a subsequent `resume-run`.
- Approval is bound to a SHA-256 manifest containing the rendered master,
  thumbnail, metadata and requested privacy. Mutation after approval fails
  closed.
- YouTube upload uses private staging only while processing and verification run.
  It then switches directly to the approved final state; there is no mandatory
  private-publication gate.
- Synthetic fixtures, tests and dry-runs never make remote writes.
- Secrets belong in the configured secret provider. Never commit OAuth tokens,
  client secrets, cookies or Playwright browser profiles.

## Verified implementation surface

| Capability | Current implementation |
| --- | --- |
| Local/PS5 export ingestion | Stable-file check, FFprobe, SHA-256 deduplication, immutable source copy and manifest via `media ingest` |
| Local editing/master | FFmpeg KEEP-segment rendering; validation can enforce exact resolution and FPS, including a 4K source contract |
| Shorts | 9:16 1080x1920 local renderer, maximum-duration guard, audio/probe QA and dry-run manifest; no automatic remote publish |
| Content analysis | Local frames/audio/transcript pipeline exists; MAX optimization must still report unavailable evidence truthfully |
| SEO/thumbnails | Evidence-aware packaging and local thumbnail candidates; chapters and all claims must be grounded in the current video |
| vidIQ | Conditional MCP integration; unavailable capabilities must be marked unavailable, never simulated as real evidence |
| YouTube publication | Private processing stage, remote read-back, thumbnail verification, final privacy update and rollback/fail-closed checks |
| Studio editor | Playwright-compatible safety boundary exists. Dry-run preview evidence works; live timeline selectors intentionally fail closed until verified against the current Studio UI |
| Analytics/learning | Basic snapshots/orchestration exist, but full retention/traffic-source experiment learning remains incomplete |

## Local commands

```bash
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev,studio]"
python -m src.interfaces.cli.main media ingest VIDEO.mp4 --source-kind ps5_export
python -m src.interfaces.cli.main publish-local VIDEO.mp4 --final-privacy public
python -m src.interfaces.cli.main approve-run RUN_ID
python -m src.interfaces.cli.main resume-run RUN_ID
```

Install FFmpeg/FFprobe and ensure both are on `PATH`. Docker is required only for
the PostgreSQL/Redis integration stack; the unit and safe local media paths do not
require Docker.

## Human-only prerequisites

1. Complete Google OAuth locally with write scope; do not paste credentials into chat.
2. Confirm the authenticated channel is `BertoRCSBPlays`.
3. Select a real source video and review its `READY_FOR_REVIEW` report.
4. Run the explicit approval and resume commands only when the report and assets
   are correct.
5. For Studio trims, visually inspect the preview. Live selector verification and
   a separate exact save confirmation are required before enabling Save.

## Known remaining limitations

- Direct live-stream capture/download is not implemented; PS5 exports are ingested
  after the recording file stabilizes.
- Full YouTube Analytics retention curves, traffic sources, AVD/AVP experiment
  persistence and statistically scoped learned patterns require real Analytics
  authorization and further adapter work.
- Live YouTube Studio timeline manipulation is intentionally disabled until its
  selectors are verified in an authenticated browser session.
- Real vidIQ and YouTube validation cannot be claimed without the corresponding
  local accounts/OAuth sessions.
