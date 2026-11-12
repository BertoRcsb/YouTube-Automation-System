---
name: arma-reforger-shorts-max
description: Prepare evidence-backed Arma Reforger Shorts for BertoRCSBPlays from research and source review through edit, SEO, render QC, and READY_FOR_REVIEW. Use for selecting, editing, packaging, re-evaluating, or planning a real Short; never use it to authorize publication.
---

# Arma Reforger Shorts Max

Produce the smallest complete, visually legible event from a real recording and stop at an immutable `READY_FOR_REVIEW` v2 package. Prefer no Short over a weak Short.

## Required authority and boundaries

Read and apply `../youtube-max-optimizer/SKILL.md` for every real video. Re-fetch and watch the current source in full, use transcript/audio as supporting evidence, inspect current YouTube data and Analytics when available, research the current market, and persist the evidence. Never optimize from metadata alone.

Before channel work, read `storage/working/channel_audit/SESSION_2026-10-30_HANDOFF.md`, then check existing progress and remote state. Do not mutate, cancel, replace, upload, schedule, or publish anything without a new exact changeset, a `READY_FOR_REVIEW` report, and explicit human approval after that report. Local tests, evidence extraction, rendering, and finalization must perform zero remote writes.

For research or adapting competitor mechanisms, read [references/research-and-originality.md](references/research-and-originality.md). For selecting and scoring events, read [references/event-taxonomy-and-rubric.md](references/event-taxonomy-and-rubric.md). For rendering, perceptual QC, SEO, finalization, or publication boundaries, read [references/technical-and-publication-gates.md](references/technical-and-publication-gates.md).

## Workflow

1. Run the YouTubeMaxOptimizer evidence workflow for the current source. Treat each source as a new case.
2. Collect current candidate-specific research. Do not silently reuse another live's snapshot.
3. Map possible events, then generate source frames and a storyboard with `live-shorts evidence`.
4. Analyze only v2 markers containing frame-backed hook, escalation, climax, payoff, and the 0-30 rubric.
5. Reject every candidate below 24/30, every candidate with clarity/payoff/final legibility below 4, and every hard-gate failure.
6. If nothing passes, generate `live-shorts recording-brief`; target one purposeful 15-30 second PS5 recording outside the live.
7. Render approved candidates with `honest_graphic`, then run `live-shorts audit-render` for source/render comparisons at hook, climax, and payoff.
8. Finalize only after the complete technical, perceptual, research, metadata, and evidence gates pass. Stop at `READY_FOR_REVIEW` with `publication_authorized=false` and `remote_writes=0`. The local flow never uploads; the separate bridge accepts only the immutable report plus exact human approval. It defaults to private and permits unlisted only with explicit `--privacy-status unlisted`; public is forbidden. Never use a weak cut merely as a preview.

Use the local Make targets documented in `docs/LIVE_SHORTS_PIPELINE.md`. Preserve legacy workspaces; a v2 reassessment belongs in a new workspace/package and cannot inherit an old approval.

## Outcome rules

- The event begins within 1.5 seconds and has no purposeless wait over 2 seconds.
- Accepted arcs are visually understandable without relying on title, music, transcript, or boolean attestations.
- The packaging promise appears in the video.
- Metadata stays in Brazilian Portuguese, starts the title with the event, uses `Arma Reforger` as context, avoids stuffing, includes exactly one contextual CTA, and binds a related video.
- Public views are descriptive observations, never causal proof. Evaluate later with choice-to-watch, retention, percentage viewed, and satisfaction signals.
- Competitor images, text, script, edit, audio, and footage are never copied; only abstract narrative mechanisms may inform an original recording or cut.
