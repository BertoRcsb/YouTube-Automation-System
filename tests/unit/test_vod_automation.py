from datetime import UTC, datetime

import pytest

from src.application.services.vod_automation import (
    VodNotAuthorizedError,
    assert_vod_authorized,
)
from src.domain.value_objects.owner_order import OwnerOrder

pytestmark = pytest.mark.unit


def _order(**overrides) -> OwnerOrder:
    base = {
        "channel_id": "UC_test",
        "target": "video123",
        "operations": frozenset({"research", "metadata", "publish"}),
        "selection_policy": "all_strong",
        "schedule_slots": ("12:00",),
        "cost_policy": "standard",
        "algorithm_versions": {"vod": "v1"},
        "issued_at": datetime.now(UTC),
        "include_vod": True,
    }
    base.update(overrides)
    return OwnerOrder(**base)


def test_live_default_order_never_authorizes_vod() -> None:
    order = _order(include_vod=False)
    with pytest.raises(VodNotAuthorizedError):
        assert_vod_authorized(order)


def test_vod_opted_in_order_without_publish_operation_is_rejected() -> None:
    order = _order(operations=frozenset({"research", "metadata"}))
    with pytest.raises(VodNotAuthorizedError):
        assert_vod_authorized(order)


def test_explicit_vod_order_with_publish_is_authorized() -> None:
    order = _order()
    assert_vod_authorized(order)  # does not raise
