from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from src.application.services.instagram_cadence import (
    BERTO_CHANNEL,
    BRT,
    ReelReservation,
    plan_instagram_slots,
)

NOW = datetime(2026, 12, 20, 10, tzinfo=UTC)  # Sunday in Brasília


def plan(*, rows=(), ids=tuple(str(i) for i in range(20)), **kwargs):
    request = {
        "channel_id": BERTO_CHANNEL,
        "account_id": "ig",
        "now": NOW,
        "reviewed_ids": ids,
        "reservations": rows,
        "inventory_complete": True,
    }
    return plan_instagram_slots(**{**request, **kwargs})


def test_local_planner_two_per_day_and_fourteen_per_editorial_week():
    result = plan()
    days = Counter(due.astimezone(BRT).date() for _, due in result)
    assert len(result) == 14
    assert len(days) == 7
    assert set(days.values()) == {2}


def test_account_scoped_reservations_and_no_duplicate_video_ids():
    rows = [
        ReelReservation("remote1", "ig", NOW + timedelta(hours=5), "0"),
        ReelReservation("other", "other-account", NOW + timedelta(hours=12), "2"),
    ]
    result = plan(rows=rows, ids=("0", "1", "1", "2"))
    assert [video_id for video_id, _ in result] == ["1", "2"]
    assert result[0][1].astimezone(BRT).hour == 19
    assert result[1][1].astimezone(BRT).date() != NOW.astimezone(BRT).date()


def test_weekly_capacity_includes_past_ledger_and_new_week_resets():
    now = NOW + timedelta(days=6)
    rows = [ReelReservation(str(i), "ig", NOW + timedelta(hours=12 * i), None) for i in range(14)]
    result = plan(rows=rows, now=now)
    assert result[0][1].astimezone(BRT).date() == (now + timedelta(days=1)).astimezone(BRT).date()


def test_refuses_no_inventory_and_non_berto_profile():
    assert plan(inventory_complete=False) == []
    assert plan(channel_id="other") == []


def test_duplicate_raw_inventory_fails_closed():
    row = ReelReservation("same", "ig", NOW, "0")
    with pytest.raises(ValueError, match="não conciliado"):
        plan(rows=[row, row])


def test_complete_flag_cannot_hide_unknown_remote_source():
    from src.application.services.instagram_cadence import (
        InstagramInventory,
        reconcile_instagram_inventory,
    )

    remote = ReelReservation("media:known", "ig", NOW, None)
    snapshot = InstagramInventory("ig", NOW, True, True, True, True, (remote,))
    with pytest.raises(ValueError, match="Fonte de Reel desconhecida"):
        reconcile_instagram_inventory(snapshot, account_id="ig", now=NOW, state={"items": {}})


def test_unknown_remote_source_resolves_by_matching_persisted_identity():
    from src.application.services.instagram_cadence import (
        InstagramInventory,
        reconcile_instagram_inventory,
    )

    remote = ReelReservation("media:known", "ig", NOW, None)
    snapshot = InstagramInventory("ig", NOW, True, True, True, True, (remote,))
    item = {
        "key": "short:instagram:ig",
        "network": "instagram",
        "account": "ig",
        "video_id": "short",
        "status": "PUBLISHED",
        "remote_id": "media:known",
        "published_at": NOW.isoformat(),
        "due_at": NOW.isoformat(),
    }
    rows = reconcile_instagram_inventory(
        snapshot, account_id="ig", now=NOW, state={"items": {}, "archived": [item]}
    )
    assert rows == (ReelReservation("media:known", "ig", NOW, "short"),)
