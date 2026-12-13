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
| Studio editor | Real Windows UI Automation bridge (`src/infrastructure/youtube/studio/`) drives the owner's already-logged-in Edge via `powershell.exe`. Reading the Shorts tab and the game-title field, and setting+saving the game title, use selectors confirmed against the real Studio UI on 2026-11-20. Related-video button and selection dialog were observed on a real Short (2026-11-20), but selection, save confirmation and subsequent readback were not verified; the operation remains fail-closed. End screens and cards were absent from that Short's navigation, which does not establish support or lack of support for long-form videos. Pinned-comment controls and the long-form timeline editor have not been verified. These operations remain fail-closed with `StudioOperationNotVerifiedError` until their controls and save/readback behavior are observed through UI Automation. On 2026-11-20, `powershell.exe` and `cmd.exe` both failed inside the agent sandbox with `UtilBindVsockAnyPort`; the same minimal PowerShell command succeeded outside the sandbox. This isolates the failure to sandboxed WSL-to-Windows interop, not the bridge script or PowerShell transport. In the permitted outside-sandbox read, Edge exposed the active Studio comments page in its browser chrome, but UI Automation returned no webpage controls or pin actions; no Studio control was activated and no change was saved. |
| Analytics/learning | Basic snapshots/orchestration exist, but full retention/traffic-source experiment learning remains incomplete |

## Local commands

```bash
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
python -m src.interfaces.cli.main media ingest VIDEO.mp4 --source-kind ps5_export
make live-research BROADCAST_ID=<broadcast-id> GAME="Arma Reforger PS5"
make prepare-live SESSION_ID=<session-id> CHANNEL_ID=<channel-id> GAME="Arma Reforger PS5" BROADCAST_ID=<broadcast-id>
make live-shorts-prepare LIVE_ID=<live-id> SOURCE=/path/to/capture.mp4 SHORTS_RESEARCH=/path/to/research.json
make live-shorts-analyze LIVE_ID=<live-id> MARKERS=/path/to/markers.json SHORTS_RESEARCH=/path/to/research.json
python -m src.interfaces.cli.main pipeline run /path/to/long-video.mp4 --game "Arma Reforger PS5" --run-id <run-id> --skip-vidiq
python -m src.interfaces.cli.main publish-local VIDEO.mp4 --final-privacy public
python -m src.interfaces.cli.main approve-run RUN_ID
python -m src.interfaces.cli.main resume-run RUN_ID
```

The live research target performs YouTube reads and stores a dated snapshot;
`prepare-live` checks the channel, game and market-reference fields before it
creates a local session. `STORAGE_PATH` isolates session and changeset outputs.
Shorts analysis stops at `REVIEW_REQUIRED` until the owner supplies visual
review decisions. The long-video `pipeline run` command prepares local artifacts
through `READY_FOR_REVIEW`; it can send analyzed frames or derived content to
the configured analysis providers, so use it only in an environment where that
data transfer is authorized. None of these preparation commands publishes.

Install FFmpeg/FFprobe and ensure both are on `PATH`. Docker is required only for
the PostgreSQL/Redis integration stack; the unit and safe local media paths do not
require Docker.

## Human-only prerequisites

1. Complete Google OAuth locally with write scope; do not paste credentials into chat.
2. Confirm the authenticated channel is `BertoRCSBPlays`.
3. Select a real source video and review its `READY_FOR_REVIEW` report.
4. Run the explicit approval and resume commands only when the report and assets
   are correct.
5. For Studio operations, keep YouTube Studio open and logged in as an active
   Edge tab/window on the Windows side of this WSL machine; `make doctor`
   reports `STUDIO BROWSER (UIA)` PASS/WARN for that reachability check.
   Related video, end screens, cards, pinned comments and timeline editing stay
   disabled until controls and save/readback behavior are verified through UI
   Automation (see the Studio editor row above).

## Known remaining limitations

- Direct live-stream capture/download is not implemented; PS5 exports are ingested
  after the recording file stabilizes.
- Full YouTube Analytics retention curves, traffic sources, AVD/AVP experiment
  persistence and statistically scoped learned patterns require real Analytics
  authorization and further adapter work.
- Live YouTube Studio timeline manipulation is intentionally disabled until its
  controls and save/readback behavior are verified in an authenticated browser
  session.
- Real vidIQ and YouTube validation cannot be claimed without the corresponding
  local accounts/OAuth sessions.
