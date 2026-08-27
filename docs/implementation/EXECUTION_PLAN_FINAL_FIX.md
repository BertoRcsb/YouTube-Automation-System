# EXECUTION PLAN — FINAL CORRECTION (DUAL PASS)

**Date**: 2026-08-26
**Protocol**: Dual Pass (Builder + Auditor per Workstream)
**Status**: BASELINE_CAPTURED

## BASELINE STATE

```
pwd: /home/ronan/YouTube-Automation-System
branch: master
last_commit: 6654e11 feat: implement FIX13-14 for Verifier (remote verify, privacy, rollback)
patch_saved: /tmp/youtube-automation-before-final-fix.patch (143KB)
```

### Quality Baseline

| Tool | Result | Status |
|------|--------|--------|
| pytest | RUNNING | bg-task-by85g3jxc |
| mypy | 15 errors | 2 files (title_scorer, claude_vision_provider) |
| ruff | 94 errors | pre-existing |

**Baseline Errors Allowed** (pre-existing):
- May not increase NEW_FAILURES
- Tracked separately in ERROR_BACKLOG if needing deterministic fix

## WORKSTREAM OWNERS

| WS | Builder | Fixes | Status |
|----|---------|-------|--------|
| 01 | BUILDER-01 | FIX 01-05 | PENDING |
| 02 | BUILDER-02 | FIX 06 | PENDING |
| 03 | BUILDER-03 | FIX 07 | PENDING |
| 04 | BUILDER-04 | FIX 08 | PENDING |
| 05 | BUILDER-05 | FIX 09 | PENDING |
| 06 | BUILDER-06 | FIX 10 | PENDING |
| 07 | BUILDER-07 | FIX 11-12 | PENDING |
| 08 | BUILDER-08 | FIX 13-14 | PENDING |
| 09 | BUILDER-09 | FIX 15-17 + FIX 20 | PENDING |
| 10 | BUILDER-10 | FIX 18-19 + Integration | PENDING |

## CRITICAL FIXES MAPPING

### FIX 01 — FULL TIMELINE
**Owner**: BUILDER-01 (WS01)
**Target**: `extract_frames()` must cover ≥95% of video duration
**Verify**: last_sample_timestamp ≥ duration * 0.95 for all videos

### FIX 02 — CONTENT IDENTITY AGNÓSTICO
**Owner**: BUILDER-01 (WS01)
**Target**: Remove hardcoded "Arma Reforger" default
**Verify**: Test fixtures for FPS, racing without Arma classification

### FIX 03 — TRANSCRIPT
**Owner**: BUILDER-01 (WS01)
**Target**: Real Whisper transcription in production composition
**Verify**: Production cannot use FakeTranscriptionProvider

### FIX 04 — ANALYSIS PROXY
**Owner**: BUILDER-01 (WS01)
**Target**: 4K video → proxy ≤1280x720 for analysis
**Verify**: Source reference preserved; render uses original

### FIX 05 — VALUE SIGNALS
**Owner**: BUILDER-01 (WS01)
**Target**: Classify ACTION, SOCIAL_INTERACTION, FUNNY, TENSION, etc.
**Verify**: Not selecting only visually beautiful frames

### FIX 06 — EDITOR
**Owner**: BUILDER-02 (WS02)
**Target**: EditPlan + RenderedVideoAsset with no overlap
**Verify**: FFmpeg fixture; final.mp4 exists; audio valid

### FIX 07 — VIDIQ CONNECT
**Owner**: BUILDER-03 (WS03)
**Target**: Persistent auth with connect/close lifecycle
**Verify**: VIDIQ_CREDITS=1 required for paid tools

### FIX 08 — MARKET RESEARCH
**Owner**: BUILDER-04 (WS04)
**Target**: YouTube Search + Trending + Channel History + Analytics
**Verify**: No fabricated data; MarketResearchBundle complete

### FIX 09 — SEO MAX
**Owner**: BUILDER-05 (WS05)
**Target**: PackagingOptimizer with title scoring (not MetadataRecovery)
**Verify**: selected_title scored; not hardcoded selection

### FIX 10 — THUMBNAIL MAX
**Owner**: BUILDER-06 (WS06)
**Target**: 3 candidates (A: ACTION, B: TENSION, C: PAYOFF) + winner
**Verify**: Candidates saved; winner with title alignment

### FIX 11 — PUBLISHER ÚNICO
**Owner**: BUILDER-07 (WS07)
**Target**: Single flow: RenderedVideoAsset → metadata → thumbnail → private upload
**Verify**: upload privacy=private first

### FIX 12 — PROCESSING WAIT
**Owner**: BUILDER-07 (WS07)
**Target**: Poll processing_status before public transition
**Verify**: PROCESSING_FAILED/TIMEOUT → no public

### FIX 13 — REMOTE VERIFICATION
**Owner**: BUILDER-08 (WS08)
**Target**: Verify title, description, tags, thumbnail, processing, privacy before public
**Verify**: Any failure → no public

### FIX 14 — PRIVACY + ROLLBACK
**Owner**: BUILDER-08 (WS08)
**Target**: set_public then verify privacy=public; rollback if needed
**Verify**: rollback_success/failed recorded; never delete auto

### FIX 15 — AUTONOMOUS-PUBLISH
**Owner**: BUILDER-09 (WS09)
**Target**: autonomous-publish uses real flow (not dry-run optimize)
**Verify**: Fake gateway only; no external write this machine

### FIX 16 — FALSE ORCHESTRATOR
**Owner**: BUILDER-09 (WS09)
**Target**: Remove production routes from master_orchestrator
**Verify**: Grep no PublicationResult hardcoded=PUBLISHED

### FIX 17 — MOCK SEO
**Owner**: BUILDER-09 (WS09)
**Target**: MockSeoProvider not importable in production composition
**Verify**: test_production_composition_has_no_mock_seo

### FIX 18 — SYNTHETIC E2E REAL
**Owner**: BUILDER-10 (WS10)
**Target**: Full golden path with synthetic FFmpeg video
**Verify**: INPUT → UNDERSTANDING → EDIT → FINAL.MP4 → RESEARCH → SEO → THUMBNAIL → PRIVATE UPLOAD → METADATA → THUMBNAIL APPLY → PROCESSING → VERIFY PRIVATE → PUBLIC → VERIFY PUBLIC → COMPLETED

### FIX 19 — FAILURE E2E
**Owner**: BUILDER-10 (WS10)
**Target**: Test scenarios: metadata_fail, processing_fail, thumbnail_fail, public_verify_fail, rollback_fail
**Verify**: set_public NOT called on any failure

### FIX 20 — CLEANUP
**Owner**: BUILDER-09 (WS09)
**Target**: Remove fake paths; update .gitignore
**Verify**: No secrets; no runtime artifacts; no large binaries

## GATES SEQUENCE

| Gate | Requires | Status |
|------|----------|--------|
| GATE_01 | BUILDER-01 + AUDITOR-01 | PENDING |
| GATE_02 | BUILDER-02 + AUDITOR-02 + WS01 integration | PENDING |
| GATE_03 | BUILDER-03 + AUDITOR-03 | PENDING |
| GATE_04 | BUILDER-04 + AUDITOR-04 | PENDING |
| GATE_05 | BUILDER-05 + AUDITOR-05 | PENDING |
| GATE_06 | BUILDER-06 + AUDITOR-06 | PENDING |
| GATE_07 | BUILDER-07 + AUDITOR-07 | PENDING |
| GATE_08 | BUILDER-08 + AUDITOR-08 | PENDING |
| GATE_09 | BUILDER-09 + AUDITOR-09 | PENDING |
| GATE_10 | BUILDER-10 + AUDITOR-10 (full E2E) | PENDING |
| GATE_11 | Failure matrix | PENDING |
| GATE_12 | Full quality (pytest/mypy/ruff) | PENDING |
| GATE_13 | GitHub readiness | PENDING |

## EXECUTION SEQUENCE

### Phase 1: BASELINE + BUILDERS SPAWN
- [x] Baseline captured
- [ ] Spawn BUILDER-01 through BUILDER-09 (parallel)
- [ ] Spawn BUILDER-10 (prep only, no wiring yet)

### Phase 2: BUILDER EXECUTION
- Each builder works on assigned fixes
- Parallel execution for WS01-WS09
- BUILDER-10 collects component integrations

### Phase 3: AUDITOR EXECUTION
- Spawn AUDITOR-01 through AUDITOR-09 as builders declare BUILDER_PASS
- Read-only verification

### Phase 4: GATE VERIFICATION
- GATE_01 through GATE_09 sequential
- Each gate requires BUILDER_PASS + AUDITOR_PASS

### Phase 5: INTEGRATION (BUILDER-10)
- Integrate components
- Wire cross-workstream flows

### Phase 6: E2E EXECUTION
- GATE_10 (Synthetic E2E)
- GATE_11 (Failure Matrix)

### Phase 7: QUALITY + CLEANUP
- GATE_12 (Full Quality)
- GATE_13 (GitHub Readiness)

### Phase 8: FINAL REPORT
- Generate structured report
- Mark PRODUCTION_READY=NOT_LIVE_VERIFIED

## SPAWNING NOW

**Status**: Ready to spawn builders
**Next Command**: Create Agent instances for BUILDER-01 through BUILDER-09

---

*This document tracks the final correction attempt. No redesign. No restart. Dual pass verification mandatory.*
