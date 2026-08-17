# Autonomous Multi-Source Pipeline V3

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
- `OptimizationEngine`
- `AutonomousPublishUseCase`
- CLI command: `autonomous-publish`
- Make target: `make autonomous-publish`

## Evidence Model

Evidence is collected as records. Missing evidence is recorded as `UNAVAILABLE` or `EMPTY`, not fabricated.

## Optimization Levels

- `RECOVERY`: metadata, analytics, channel history
- `MULTI_SOURCE`: recovery plus search and trending sources when available
- `MAX`: multi-source plus vidIQ watch/transcript when available

## Approval

Approval is machine-driven through `AutoApprovalPolicy`.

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

The current autonomous publish workflow writes:

- snapshot JSON
- changeset JSON

The flow is designed to reuse the existing safe publication model already present in `src/interfaces/cli/main.py`.

## Notes

- Optional providers may fail independently.
- Missing vidIQ credit or capability should not imply fabricated evidence.
- If future work adds real remote write orchestration here, it must preserve the snapshot / verify / rollback flow.
