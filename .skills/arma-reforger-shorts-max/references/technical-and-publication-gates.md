# Technical, perceptual, SEO, and publication gates

Use this reference before rendering, auditing a render, finalizing metadata, or proposing a remote action.

## BertoRCSBPlays vertical policy

Use `honest_graphic` only. Preserve 100% of the 16:9 gameplay frame centered over a subtle blurred duplicate. `center_crop` may remain available to unrelated generic renderer callers, but it is forbidden in this channel workflow.

- Native 1920x1080 produces 1080x1920.
- Native 1280x720 produces 720x1280.
- Never upscale; preserve native cadence up to 60 fps.
- Encode H.264 CRF 17 or better and AAC 192 kbps.
- Record layout mode, retained field of view, gameplay rectangle, source/render hashes, and probes.

## RenderQC v2

Generate source/render/comparison frames at hook, climax, and payoff, each with SHA-256. A human must confirm the full-frame action remains visible, no apparent zoom exists, text avoids enemy/crosshair/kill feed/critical HUD, sharpness is acceptable, and native action/radio/dialogue audio is clear. Missing comparisons or manual booleans without the paired frames fail.

## SEO gate

- Start the title with the concrete event; use `Arma Reforger` as context.
- The promise must appear in the video and be supported by VisualBeat evidence.
- Write a unique factual description with exactly one approved contextual CTA at the end.
- Use few hashtags and only useful spelling/term variants as tags; no stuffing.
- Require a valid related video for the source live/VOD.

## Finalization and remote boundary

Local completion requires full playback, storyboard approval, fresh research, valid source/render/frame hashes, rubric gates, perceptual QC, and an immutable `READY_FOR_REVIEW` v2 payload. The payload must state `publication_authorized=false` and `remote_writes=0`.

Legacy approvals do not carry into v2. Before canceling, replacing, uploading, scheduling, or publishing, read current remote state, create a separate exact changeset, show it to the human, and obtain explicit approval after the report. If the payload changes, approval expires.
