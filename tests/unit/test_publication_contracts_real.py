"""Local publication authority and scheduling contracts; no network clients."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from src.application.services.authority.order_ledger import OrderLedger, OrderLedgerError
from src.application.services.daily_publication import _started_after_preparation
from src.application.services.publication.publication_gateway import _readback_field_matches
from src.application.services.social_publication import _backfill_slots, _slots
from src.domain.value_objects.owner_order import OwnerOrder


def _register_review(tmp_path):
    ledger = OrderLedger(root=tmp_path / "orders")
    package = tmp_path / "review.json"
    package.write_text('{"title":"reviewed"}', encoding="utf-8")
    order = OwnerOrder(
        channel_id="channel-A",
        target="video-A",
        operations=frozenset({"metadata"}),
        selection_policy="all_strong",
        schedule_slots=(),
        cost_policy="standard",
        algorithm_versions={},
        issued_at=datetime.now(UTC),
    )
    auth = ledger.register(
        "order-1",
        order,
        package_path=str(package),
        payload_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
    )
    return ledger, auth, package


def test_actual_ledger_refuses_non_object_record(tmp_path):
    ledger, auth, _ = _register_review(tmp_path)
    ledger.check(auth, channel_id="channel-A", operation="update_metadata", target="video-A")
    (ledger.root / "order-1.json").write_text("[]", encoding="utf-8")
    with pytest.raises(OrderLedgerError, match="not an object"):
        ledger.authorization_for("order-1")
    with pytest.raises(OrderLedgerError, match="not an object"):
        ledger.check(auth, channel_id="channel-A", operation="update_metadata", target="video-A")


def test_actual_ledger_refuses_wrong_channel_hash_and_finalized(tmp_path):
    ledger, auth, package = _register_review(tmp_path)
    with pytest.raises(OrderLedgerError, match="authorizes channel"):
        ledger.check(auth, channel_id="channel-B", operation="update_metadata", target="video-A")
    reviewed = package.read_bytes()
    package.write_bytes(b'{"title":"tampered"}')
    with pytest.raises(OrderLedgerError, match="changed since"):
        ledger.check(auth, channel_id="channel-A", operation="update_metadata", target="video-A")
    package.write_bytes(reviewed)
    ledger.finalize("order-1")
    with pytest.raises(OrderLedgerError, match="already finalized"):
        ledger.check(auth, channel_id="channel-A", operation="update_metadata", target="video-A")


def test_readback_comparison_is_narrow_and_fail_closed():
    assert _readback_field_matches("same description ", "same description")
    assert _readback_field_matches(["b", "a"], ["a", "b"])
    assert not _readback_field_matches(["a", "extra"], ["a", "b"])
    assert not _readback_field_matches(None, "expected")
    assert not _readback_field_matches("changed", "expected")


def test_live_session_fallback_requires_matching_date():
    started = datetime(2026, 12, 26, 1, 0, tzinfo=UTC)
    assert _started_after_preparation(started, {"date": "2026-12-25"})
    assert not _started_after_preparation(started, {"date": 20261225})
    assert not _started_after_preparation(started, {"date": "2026-12-26"})
    assert _started_after_preparation(
        started, {"created_at": (started - timedelta(hours=2)).isoformat()}
    )


def test_social_slots_keep_cap_and_busy_dates():
    now = datetime(2026, 12, 26, 13, 0, tzinfo=UTC)
    already = [{"dueAt": "2026-12-26T22:00:00+00:00", "status": "scheduled"}]
    slots = _slots(now, already, 20)
    assert len(slots) == 6
    assert already[0]["dueAt"] not in slots
    assert len(set(slots)) == len(slots)
    later = _backfill_slots(now, already, 3, ["19:00", "21:00"])
    assert len(later) == 3
    assert already[0]["dueAt"] not in later
