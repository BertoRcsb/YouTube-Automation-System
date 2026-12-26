# Legacy publication: local contracts and remote acceptance gaps

Base: 7de9aab7a84cf13247ecce68dc1d93bdea382600. Cloud-only additive
correction; no authenticated YouTube or vidIQ operation performed.

## Defects and correction

- The current resume entry point dispatches through `_publish_run_via_gateway`.
  It formerly checked only the existence of an upload video ID. A gateway
  receipt with failed/pending processing (including a poll timeout) could
  continue to subsequent writes. The extracted pure
  `require_verified_publication_result` requires completed processing AND a
  boolean true readback. Persist the upload ID and receipt first; a rejected
  upload records WAIT_PROCESSING/PUBLISH failure without finalizing the order.
  The gateway's existing immutable attempt record continues to reconcile the
  same remote ID on retry. The cloud tests do not claim a remote retry occurred.
- Apply the same receipt predicate to metadata, thumbnail, schedule,
  visibility and playlist stages before order finalization. The gateway
  already restores and verifies metadata/privacy snapshots on readback
  divergence. Its remote rollback behavior remains intact.
- Require thumbnail content verification in the legacy gateway. An old
  successful thumbnail receipt may have been generated under URL-only
  verification, so perform one additional bounded real CDN-content readback
  before any visibility intent, and stop if unsuccessful. No second thumbnail
  write is introduced by this extra read. This adds read latency/resource
  consumption, not a write, and is NOT proof of a specific CDN image.

## Evidence and explicit limits

| Former fake E2E scenario | Local gate | Real external acceptance |
|---|---|---|
| Processing failed / timeout | PASS: pure status matrix, value-object identity and AST dispatch/persistence order | NOT_RUN: no authorized test video or account |
| Metadata mismatch | PASS: exact field comparison; failed readback cannot advance | NOT_RUN: YouTube metadata write/readback |
| Thumbnail mismatch | PASS: URL path logic, receipt gate and real verifier wired before visibility | NOT_RUN: actual CDN/content verification |
| Public readback fails / rollback fails | PASS: local snapshot comparison and failure receipt refused; existing remote rollback untouched | NOT_RUN: visibility mutation, rollback and verified restoration |
| vidIQ unavailable | PASS: real EvidenceAggregator with no providers; honest UNAVAILABLE/RECOVERY reason and empty payload | NOT_RUN: live vidIQ service failure |
| vidIQ insufficient credits | ADDRESSED test uses real CreditBudgetGuard and temp ledger; no debit on refusal | NOT_RUN locally: cloud .venv lacks httpx; pip dependency install could not resolve PyPI. No credit/API call was made. |

Cloud command (Python 3.13.5):
` .venv/bin/python -m unittest -v tests.unit.test_legacy_publication_local_contracts.TestLocalPublicationPolicy `
returned 7 passed. Credit-policy test import failed with missing httpx.
Ruff/mypy/pytest NOT_RUN in cloud due missing packages; no suppressed gates.

Execute both classes on the fully provisioned candidate before merging;
run genuine PostgreSQL/real local tests as required by CI. Do not mark the
external scenarios PASS without separately authorized real integrations.

## P1 convergence: fresh readback and safe resume

The earlier receipt predicate is now complemented by current release checks:
- A remembered upload must match a durable stable candidate-key attempt (ID,
  channel, reviewed source hash); missing or inconsistent identity blocks a
  duplicate insert. A known visible, already-scheduled or uncertain video
  requires manual reconciliation before any new write. Gateway still handles
  unknown lost-insert-response reconciliation; private staging is rechecked.
- Authorized playlist membership precedes visibility/schedule.
- Check current processing, actual thumbnail content, required playlist
  membership, then latest snippet/visibility/schedule BEFORE promotion. After
  any visibility/schedule mutation, repeat all checks with reviewed visibility
  and exact timezone-aware publishAt. Recheck the ledger immediately before
  finalizing. Cached successful receipts cannot substitute current readback.
- Metadata comparison retains existing normalization (trailing whitespace,
  tag order). The source hash is a LOCAL attestation, not a YouTube file hash.
  Current mismatch marks PUBLISH failed/reconciled false, no automatic
  downgrade or compensating write. Existing gateway rollback is unchanged.
- Each fresh check uses bounded CDN read and real processing/snippet/optional
  playlist reads; these sequential reads are not an atomic remote snapshot.

Cloud 3.13.5: TestLocalPublicationPolicy (7) + TestLocalCurrentReleaseReadback
(5) = 12 PASS. New tests cover stale/current status, actual timestamp timezone
equivalence, stable attempt identity, manual visible/scheduled blocker and
dispatch ordering. Actual remote acceptance remains NOT_RUN; credit-policy
test remains NOT_RUN due missing httpx. No mock, credentials, remote API call,
commit or push.

## Residual P1 artifact binding and P2 scheduled scope

Current CDN thumbnail readback now receives a private temporary snapshot whose
bytes are SHA-256 bound to the exact reviewed thumbnail, not a mutable source
path. Before and after CDN verification, reload durable run state, recheck
approval manifest SHA, `_verify_release`, canonical paths and OwnerOrder
package; revalidate again immediately before visibility/schedule and before
finalization. Both local source and snapshot SHA are checked before/after use.
The snapshot is only a comparator for CDN readback, never uploaded. An alias,
symlink or changed file fails closed, including changed content during the
CDN operation. The approved rendered and thumbnail paths/hashes must agree
with the immutable OwnerOrder release package. Repeated artifact hashing
adds local I/O; sequential remote readbacks still cannot be an atomic snapshot.
The returned source hash remains only a local attestation, not a CDN/media
hash. No test claimed remote verification.

The complete operation scope is now checked before OAuth or any write:
`schedule` is required even for `private` releases with publishAt; immediate
public/unlisted requires `set_privacy`, and approved playlist membership
requires `add_to_playlist`. Missing scope blocks before partial upload.
No authority or validation weakened.

Final cloud local tests: TestLocalPublicationPolicy (7),
TestLocalCurrentReleaseReadback (5), TestLocalApprovedArtifactsAndScope (3)
= 15 PASS. Tests mutate real temporary files (before/during verification and
the snapshot), reject a canonical-path symlink on Linux, reject path aliases,
and test private scheduled operation scope. AST checks ensure authorization
scope precedes OAuth and hash gates surround CDN/before promotion/finalize.
Ruff/mypy/pytest and credit guard remain NOT_RUN in dependency-limited cloud.
All external operations remain NOT_RUN.

## Residual P1 dual approval: visibility and schedule

The review manifest SHA now binds canonical final privacy and publishAt
(including explicit null). Local state and the actual immutable release
manifest must agree; the OwnerOrder package receives the same comparison
before OAuth, and the resulting approved values alone drive intent scope,
visibility and scheduling. Timezone-aware schedules are normalized to UTC;
semantically equivalent offsets are accepted, naive/malformed values are
not. Existing approvals without the explicit new field cannot match the
new review hash: prepare a new READY_FOR_REVIEW package and obtain a fresh
approval/OwnerOrder; never repair approval hashes automatically.
Quality warnings still force private; a scheduled public transition is
rejected under that restriction. The review report includes publishAt UTC.

Actual ReleaseBuilder/ReleaseManifest regression: write five real temporary
artifacts, serialize the private unscheduled release, mutate only privacy
and/or publishAt in the serialized manifest; the original builder still
verifies the five artifacts, but binding rejects the altered package.
Equivalent UTC offsets pass; absent explicit fields, changed schedule and
invalid timestamp fail closed. 17 local tests PASS using system Python
with its installed Pydantic 2.13.4, no network, mocks or credentials.
Remote acceptance, full pytest/mypy/Ruff and credit guard remain NOT_RUN.

## Substituição rastreável dos nove E2E obsoletos

Os 9 resultados simulados (7 falhos e 2 aparentes PASS antes da operação)
não constituem aceite do contrato atual. Os módulos históricos permanecem
no Git 7de9aab; foram substituídos pelos contratos reais locais agora
obrigatórios, com correspondência e critérios remotos em
docs/publication-contract-evidence.md e gate permanente no classificador.
A arquitetura de rollback agora tem verificação local específica de
recusa de recibo falho e AST do ramo de erro, sem executar API.
Todas as aceitações externas continuam NOT_RUN; nenhuma escrita externa.
