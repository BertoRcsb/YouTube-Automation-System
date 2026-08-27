# Autonomous Multi-Source Pipeline V3

Status: superseded by the local golden path in `src/interfaces/cli/pipeline_commands.py`.

This document describes the implementation currently in the repository.

## Goals

- Collect evidence from multiple real sources when available.
- Degrade gracefully when optional providers are unavailable.
- Avoid fabricated evidence.
- Preserve safe read-modify-write behavior for remote metadata updates.

## Implemented Building Blocks

- `EvidenceRecord`, `EvidenceBundle`, `EvidenceSource`, `EvidenceStatus`, `OptimizationLevel`
- `EvidenceAggregator`
- `AutoApprovalPolicy`
- local golden-path CLI: `publish-local`
- review gate CLI: `approve-run`
- resumable remote CLI: `resume-run`
- Make targets: `make publish-local`, `make approve-run`, `make resume-run`

## Evidence Model

Evidence is collected as records. Missing evidence is recorded as `UNAVAILABLE` or `EMPTY`, not fabricated.

## Optimization Levels

- `RECOVERY`: metadata, analytics, channel history
- `MULTI_SOURCE`: recovery plus search and trending sources when available
- `MAX`: multi-source plus vidIQ watch/transcript when available

## Approval

Remote-write approval is human-gated after a `READY_FOR_REVIEW` report.

Current implementation checks:

- no mock usage
- no fabricated evidence
- video identity validity
- metadata validity
- title validity
- description validity
- YouTube OAuth validity
- remote snapshot availability
- confidence threshold

Default threshold:

- `0.70`

## Publishing

The current local golden path writes:

- pipeline state JSON
- `READY_FOR_REVIEW.md`
- rendered `final.mp4`
- thumbnail candidates

Remote upload/publication is only performed by `resume-run` after `approve-run`.

## Notes

- Optional providers may fail independently.
- Missing vidIQ credit or capability should not imply fabricated evidence.
- If future work adds real remote write orchestration here, it must preserve the snapshot / verify / rollback flow.
