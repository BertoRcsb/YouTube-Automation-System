# AUDITOR PROTOCOL — INDEPENDENT VERIFICATION

**Effective**: 2026-08-26
**Status**: STANDING BY FOR BUILDER PASS DECLARATIONS

## AUDITOR ROLE

- **READ-ONLY**
- No code fixes
- No commits
- No changes
- Verification only

## AUDITOR METHODOLOGY

For each workstream:

### 1. SPEC REVIEW
- Read assigned FIXes
- Understand requirements
- Identify must-verify assertions

### 2. DIFF INSPECTION
- `git diff <workstream-branch>` (if isolated)
- or grep affected files for changes
- Trace control flow
- Look for bypass patterns

### 3. IMPLEMENTATION CHECK
- Read implementation code
- Check for:
  - `# TODO`, `# FIXME`, hardcodes
  - `NotImplemented`, `raise NotImplementedError`
  - Placeholder returns
  - False success paths

### 4. TEST EXECUTION
- Run unit tests for module
- Run integration tests
- Look for:
  - Skipped tests (`@pytest.mark.skip`)
  - Mock-only verification
  - Fixture dependencies
  - False positives

### 5. NEGATIVE TESTS
- Try to break implementation
- Test boundary conditions
- Test error paths
- Test with invalid inputs

### 6. WIRING CHECK
- Trace calls from entry points
- Verify production composition (no Mocks/Fakes)
- Check for hardcoded values
- Verify config vs. hardcode

### 7. GATE ASSERTIONS
- Gate-specific verifications
- Cross-module dependencies
- Contract enforcement

## AUDITOR OUTPUT FORMAT

```
AUDITOR_<N>_REPORT = {
  "builder_id": "BUILDER-01",
  "ws": "WS01",
  "audit_status": "PASS|FAIL",
  "findings": [
    {
      "severity": "BLOCKER|HIGH|MEDIUM|LOW",
      "category": "CODE|CONTRACT|CONFIGURATION|TEST|DOCUMENTATION",
      "file": "path/to/file.py",
      "line": 123,
      "issue": "description",
      "evidence": "what was found",
      "why_blocks": "reason for fail (if blocker)"
    }
  ],
  "gate_assertions": {
    "GATE_01_TIMELINE_COVERAGE": "PASS|FAIL|BLOCKED",
    "GATE_01_REAL_TIMESTAMPS": "PASS|FAIL|BLOCKED",
    "GATE_01_GAME_AGNOSTIC": "PASS|FAIL|BLOCKED",
    // ... per-gate assertions
  },
  "test_results": {
    "total": 100,
    "passed": 100,
    "failed": 0,
    "skipped": 0,
    "coverage_delta": "+5%" // vs baseline
  },
  "recommendation": "PASS|FAIL|BLOCKED_ON_ISSUE",
  "notes": "free text"
}
```

## AUDITOR CHECKLIST

### Code Patterns to Flag
- [ ] "Mock" / "Fake" in production flow
- [ ] "TODO" / "FIXME" / "NotImplemented"
- [ ] Hardcoded values (numbers, strings, file paths)
- [ ] `.skip()` on tests
- [ ] `pass` statement in production code (without reason)
- [ ] Placeholder return values
- [ ] `assert` (should be runtime check)
- [ ] Commented-out code
- [ ] Dead imports

### Configuration Checks
- [ ] Environment variables properly read
- [ ] Defaults are intentional (not just convenience)
- [ ] No credentials hardcoded
- [ ] Config sources documented

### Integration Checks
- [ ] Production composition excludes Mocks
- [ ] Fake gateways only used in tests
- [ ] Real providers in production path
- [ ] Fallback / degradation intentional
- [ ] Error handling non-silent

### Test Checks
- [ ] All code paths tested
- [ ] Failure cases tested
- [ ] Boundary conditions tested
- [ ] No mock-only assertions
- [ ] Tests use realistic fixtures
- [ ] No flaky tests

### Documentation
- [ ] Contracts documented
- [ ] State machines documented
- [ ] Error codes documented
- [ ] Requirements traced to tests

## GATE-SPECIFIC AUDIT

### GATE 01 — VIDEO UNDERSTANDING

**Must Verify**:
- [ ] extract_frames covers ≥95% of duration
  - Test: 1500s with 100 frames → last ≥1425s
  - Test: 1800s with 100 frames → last ≥1710s
- [ ] Timestamps are REAL (from ffprobe position, not inferred)
- [ ] ContentIdentity without Arma default
  - Test FPS game: not classified as Arma
  - Test racing: not classified as Arma
- [ ] Transcript contract (AVAILABLE|UNAVAILABLE|FAILED)
- [ ] 4K proxy created for analysis
- [ ] Source reference preserved (original 4K)
- [ ] Value signals present in result

**Fail If**:
- Any frame at <5% of duration
- Timestamps reconstructed/inferred
- Arma as default
- Transcript missing contract
- Proxy > 1280x720
- Source not preserved
- No value signals

### GATE 02 — EDITOR

**Must Verify**:
- [ ] No segment overlaps (validator enforced)
- [ ] FFmpeg REAL (not mocked)
- [ ] Synthetic fixture exists and works
- [ ] final.mp4 exists
- [ ] ffprobe validation passes
- [ ] Audio stream present
- [ ] Resolution preserved (esp. 4K)

**Fail If**:
- Overlaps possible
- FFmpeg mocked
- final.mp4 missing
- ffprobe check skipped
- Audio not validated
- Resolution not preserved

### GATE 03 — VIDIQ

**Must Verify**:
- [ ] client.connect() before tools
- [ ] client.list_tools() called
- [ ] client.close() in finally
- [ ] VIDIQ_CREDITS env gate
- [ ] Tool costs dynamic (not hardcoded)
- [ ] Insufficient credits degrades (not fails)

**Fail If**:
- connect/close missing
- hardcoded allow_credits
- costs hardcoded
- insufficient credits kills pipeline

### GATE 04 — MARKET RESEARCH

**Must Verify**:
- [ ] YouTube Search implemented
- [ ] YouTube Trending implemented
- [ ] Channel History implemented
- [ ] No fabricated data
- [ ] UNAVAILABLE states handled
- [ ] MarketResearchBundle complete

**Fail If**:
- Any provider mocked
- Fabricated data returned
- UNAVAILABLE not handled
- Bundle incomplete

### GATE 05 — SEO MAX

**Must Verify**:
- [ ] PackagingOptimizer exists (not MetadataRecovery)
- [ ] Title candidates scored
- [ ] selected_title scored (not [0])
- [ ] MAX ≠ RECOVERY

**Fail If**:
- MetadataRecoverySeoProvider used for MAX
- Title selection hardcoded
- No scoring present

### GATE 06 — THUMBNAIL MAX

**Must Verify**:
- [ ] 3 candidates generated (A, B, C)
- [ ] Candidate files exist
- [ ] Winner selected with title alignment
- [ ] Web research real (if unavailable: explicit UNAVAILABLE)

**Fail If**:
- <3 candidates
- Candidates not saved
- Web fabricated
- No title alignment

### GATE 07 — PRIVATE PUBLISHER

**Must Verify**:
- [ ] Upload privacy=PRIVATE first
- [ ] Metadata applied
- [ ] Thumbnail applied
- [ ] Processing checked before public

**Fail If**:
- First upload public
- Metadata skipped
- Thumbnail skipped
- Processing not checked

### GATE 08 — VERIFY/PUBLIC

**Must Verify**:
- [ ] Pre-public verify called
- [ ] Verify failure blocks public
- [ ] Rollback implemented
- [ ] Rollback recorded

**Fail If**:
- public set without verify
- verify failure doesn't block
- no rollback
- rollback not recorded

### GATE 09 — PRODUCTION COMPOSITION

**Must Verify**:
- [ ] MockSeoProvider not reachable
- [ ] False orchestrator not reachable
- [ ] autonomous-publish real

**Fail If**:
- Mock reachable
- False paths remain
- autonomous-publish hardcoded

### GATE 10 — FULL SYNTHETIC E2E

**Must Verify**:
- [ ] Synthetic video → final.mp4 ✓
- [ ] final.mp4 used for upload ✓
- [ ] Metadata applied ✓
- [ ] Thumbnail applied ✓
- [ ] Processing succeeded ✓
- [ ] Pre-public verify passed ✓
- [ ] Public set ✓
- [ ] Post-public verify passed ✓

**Fail If**:
- Any step missing
- final.mp4 not used
- upload not PRIVATE first

### GATE 11 — FAILURE MATRIX

**Must Verify**:
- [ ] metadata_fail → no public ✓
- [ ] processing_fail → no public ✓
- [ ] thumbnail_fail → no public ✓
- [ ] public_verify_fail → no public ✓
- [ ] rollback_fail → attention_required ✓

**Fail If**:
- set_public called despite failure
- rollback not recorded

### GATE 12 — FULL QUALITY

**Must Verify**:
- [ ] pytest: NEW_FAILURES = 0
- [ ] mypy: NEW_ERRORS = 0
- [ ] ruff: NEW_VIOLATIONS = 0

**Allowed**:
- Pre-existing baseline errors
- Environment-specific errors

**Fail If**:
- ANY new error
- NEW_FAILURES > 0

### GATE 13 — GITHUB READINESS

**Must Verify**:
- [ ] No secrets tracked
- [ ] No credentials in code
- [ ] No large binaries
- [ ] No runtime artifacts
- [ ] .gitignore correct
- [ ] No .local.json
- [ ] .git clean

**Fail If**:
- ANY secret found
- Storage artifacts tracked
- Credentials exposed

## AUDITOR SPAWN TRIGGER

Each auditor spawns when builder declares:

```
BUILDER_<N>_STATUS = PASS
```

Auditor receives:
- SPEC of workstream
- Builder's diff
- Builder's test results
- Full codebase (read-only)

Auditor executes immediately:
1. Spec review
2. Diff inspection
3. Implementation check
4. Test execution
5. Negative tests
6. Wiring check
7. Gate assertions

Auditor outputs:

```
AUDITOR_<N>_STATUS = PASS | FAIL
AUDITOR_<N>_FINDINGS = [...]
GATE_<N>_READY = PASS | FAIL
```

## CONSENSUS RULE

**GATE PASS ONLY WHEN**:

```
BUILDER_PASS
AND
AUDITOR_PASS
```

If:

```
BUILDER_PASS
AND
AUDITOR_FAIL
```

Result:

```
GATE = FAIL
```

No negotiation.
No partial.

---

*Auditor protocol ensures dual-eye verification. No single perspective determines gate pass.*
