# Claude Instructions

Before any analysis, command, or edit, read in this order:

1. [`origins.md`](origins.md) — canonical behavior and invariants;
2. [`README.md`](README.md) — operational entry point;
3. the code related to the task.

Authority is ordered as follows: platform rules, system instructions, and safety;
the owner's current explicit order; `origins.md`; README; then code defaults.
Implement only the requested scope. Never weaken authorization, evidence,
idempotency, rollback, or readback gates.

For real channel work, also read `docs/AGENTS_NOTES.md`, inspect
`storage/working/channel_audit/apply_progress.json`, and follow
`.skills/youtube-max-optimizer/SKILL.md`. Do not repeat already applied work.

`prepara a live` is local preparation and never authorizes a remote write.
Only `live ativa` authorizes the exact prepared live package, and only
`publicar` authorizes prepared session items. vidIQ is used only when the
owner's current order explicitly requests it and is never a workflow blocker.
