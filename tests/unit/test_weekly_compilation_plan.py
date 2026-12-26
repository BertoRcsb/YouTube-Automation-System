from copy import deepcopy
from datetime import UTC, date, datetime

from src.application.services.weekly_compilation_plan import plan_weekly_compilation

CHANNEL = "own"
WEEK = date(2026, 12, 13)
NOW = datetime(2026, 12, 20, 3, tzinfo=UTC)


def row(n, ended, *, channel=CHANNEL, phase="LIVE_FINISHED", height=1080):
    sid, lid, digest = f"s{n}", f"{n:011d}", f"{n:064x}"
    state = {
        "session_id": sid,
        "live_id": lid,
        "channel_id": channel,
        "phase": phase,
        "status": phase,
        "ended_at": ended,
        "source": {"sha256": digest},
    }
    proof = {
        "session_id": sid,
        "live_id": lid,
        "channel_id": channel,
        "source_sha256": digest,
        "owner_verified": True,
        "native_verified": True,
        "decode_verified": True,
        "audio_verified": True,
        "editorial_reviewed": True,
        "width": 1920,
        "height": height,
        "duration_seconds": 200,
        "segments": [{"start": 0, "end": 90, "reason": "reviewed"}],
    }
    return state, proof


def plan(rows, **kwargs):
    states, proof = zip(*rows, strict=False) if rows else ([], [])
    return plan_weekly_compilation(
        states,
        proof,
        channel_id=CHANNEL,
        week_start=WEEK,
        now=kwargs.pop("now", NOW),
        minimum_reviewed_seconds=80,
        **kwargs,
    )


def test_brt_split_and_stable_hash():
    a = row(1, "2026-12-17T02:59:00+00:00")
    b = row(2, "2026-12-17T03:00:00+00:00")
    result = plan([b, a], mode="split")
    assert result["effective_mode"] == "split"
    assert [p["sources"][0]["live_id"] for p in result["plans"]] == [
        a[0]["live_id"],
        b[0]["live_id"],
    ]
    assert result["plans"] == plan([a, b], mode="split")["plans"]
    assert plan([a, b], mode="split", existing_manifests=result["plans"])["status"] == "PLAN_ONLY"
    assert (
        plan([a, b], mode="single", existing_manifests=result["plans"])["status"]
        == "RESERVATION_CONFLICT"
    )


def test_insufficient_and_fallback_and_week_close():
    a = row(1, "2026-12-13T10:00:00+00:00")
    assert plan([a], mode="split")["effective_mode"] == "single"
    assert plan([], mode="single")["status"] == "INSUFFICIENT_EVIDENCE"
    assert (
        plan([a], now=datetime(2026, 12, 20, 2, 59, tzinfo=UTC))["status"] == "WAITING_WEEK_CLOSE"
    )


def test_exclude_bad_evidence_wrong_channel_active_duplicates():
    timestamp = "2026-12-15T09:00:00+00:00"
    a = row(1, timestamp, channel="other")
    b = row(2, timestamp, phase="LIVE_ACTIVE")
    c = row(3, timestamp, height=720)
    d = row(4, timestamp)
    d[1]["native_verified"] = False
    e = row(5, timestamp)
    f = row(6, timestamp)
    f[0]["source"]["sha256"] = e[0]["source"]["sha256"]
    f[1]["source_sha256"] = e[1]["source_sha256"]
    g = row(7, timestamp)
    result = plan([a, b, c, d, e, f, g, deepcopy(g)])
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["plans"] == []


def test_invalid_timecodes_and_missing_provenance():
    a = row(1, "2026-12-19T09:00:00+00:00")
    a[1]["segments"].append({"start": 50, "end": 100, "reason": "overlap"})
    assert plan([a])["status"] == "INSUFFICIENT_EVIDENCE"
    b = row(2, "2026-12-19T09:00:00+00:00")
    del b[1]["owner_verified"]
    assert plan([b])["status"] == "INSUFFICIENT_EVIDENCE"


def test_status_conflict_and_adulterated_or_partial_manifest():
    a = row(1, "2026-12-15T09:00:00+00:00")
    b = row(2, "2026-12-18T09:00:00+00:00")
    a[0]["status"] = "LIVE_ACTIVE"
    assert plan([a])["status"] == "INSUFFICIENT_EVIDENCE"
    a[0]["status"] = "LIVE_FINISHED"
    existing = plan([a, b], mode="split")["plans"]
    assert (
        plan([a, b], mode="split", existing_manifests=existing[:1])["status"]
        == "RESERVATION_CONFLICT"
    )
    bad = deepcopy(existing)
    bad[0]["sources"] = []
    assert plan([a, b], mode="split", existing_manifests=bad)["status"] == "RESERVATION_CONFLICT"


def test_exclusions_stable():
    a = row(1, "2026-12-15T09:00:00+00:00", height=720)
    b = row(2, "2026-12-18T09:00:00+00:00", phase="LIVE_ACTIVE")
    assert plan([a, b]) == plan([b, a])


def test_malformed_numeric_evidence_fails_closed():
    timestamp = "2026-12-19T09:00:00+00:00"
    for invalid in (None, False, "1080", float("inf"), float("nan"), 10**400):
        for field in ("width", "height", "duration_seconds"):
            state, proof = row(1, timestamp)
            proof[field] = invalid
            assert plan([(state, proof)])["status"] == "INSUFFICIENT_EVIDENCE"
        for field in ("start", "end"):
            state, proof = row(1, timestamp)
            proof["segments"][0][field] = invalid
            assert plan([(state, proof)])["status"] == "INSUFFICIENT_EVIDENCE"


def test_non_string_reservation_key_is_a_conflict():
    a = row(1, "2026-12-19T09:00:00+00:00")
    existing = plan([a])["plans"]
    for invalid in (None, False, [], {}):
        bad = deepcopy(existing)
        bad[0]["key"] = invalid
        assert plan([a], existing_manifests=bad)["status"] == "RESERVATION_CONFLICT"
