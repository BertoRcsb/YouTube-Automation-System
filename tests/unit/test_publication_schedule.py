from datetime import UTC, date, datetime, timedelta

import pytest

from src.application.services.publication_schedule import (
    assign_slots,
    load_schedule,
    post_live_policy,
)

SCHEDULE = {
    "timezone": "America/Sao_Paulo",
    "shorts": {"time": "20:00", "start_offset_days": 1, "step_days": 1},
    "cuts": {"time": "12:00", "start_offset_days": 1},
    "gameplay": {"time": "12:00", "start_offset_days": 2},
}
LIVE_DAY = date(2026, 12, 1)
NOW = datetime(2026, 12, 2, 3, 0, tzinfo=UTC)  # 00:00 BRT on the 2nd


def _brt(value):
    return value.astimezone(UTC) - timedelta(hours=3)


def test_staggered_one_short_per_day_and_long_formats():
    out = assign_slots(
        ["shorts", "shorts", "shorts", "cuts", "gameplay"],
        live_day=LIVE_DAY,
        now=NOW,
        schedule=SCHEDULE,
    )
    days = [(kind, _brt(when).strftime("%d %H:%M")) for _, kind, when in out]
    assert days == [
        ("shorts", "02 20:00"),
        ("shorts", "03 20:00"),
        ("shorts", "04 20:00"),
        ("cuts", "02 12:00"),
        ("gameplay", "03 12:00"),
    ]


def test_taken_slots_are_skipped():
    taken = [datetime(2026, 12, 2, 23, 0, tzinfo=UTC)]  # 20:00 BRT on the 2nd
    out = assign_slots(["shorts"], live_day=LIVE_DAY, taken=taken, now=NOW, schedule=SCHEDULE)
    assert _brt(out[0][2]).strftime("%d %H:%M") == "03 20:00"


def test_past_slots_move_forward():
    late = datetime(2026, 12, 3, 5, 0, tzinfo=UTC)  # 02:00 BRT on the 3rd
    out = assign_slots(["cuts"], live_day=LIVE_DAY, now=late, schedule=SCHEDULE)
    assert _brt(out[0][2]).strftime("%d %H:%M") == "03 12:00"


MULTI = {
    "timezone": "America/Sao_Paulo",
    "shorts": {"times": ["12:00", "20:00"], "start_offset_days": 1, "step_days": 1},
    "cuts": {"time": "17:00", "start_offset_days": 1},
    "gameplay": {"time": "17:00", "start_offset_days": 2},
}


def test_two_shorts_per_day_and_long_formats_at_five_pm():
    out = assign_slots(
        ["shorts"] * 5 + ["cuts", "gameplay"], live_day=LIVE_DAY, now=NOW, schedule=MULTI
    )
    days = [(kind, _brt(when).strftime("%d %H:%M")) for _, kind, when in out]
    assert days == [
        ("shorts", "02 12:00"),
        ("shorts", "02 20:00"),
        ("shorts", "03 12:00"),
        ("shorts", "03 20:00"),
        ("shorts", "04 12:00"),
        ("cuts", "02 17:00"),
        ("gameplay", "03 17:00"),
    ]


def test_taken_noon_moves_to_same_day_evening():
    taken = [datetime(2026, 12, 2, 15, 0, tzinfo=UTC)]  # 12:00 BRT on the 2nd
    out = assign_slots(
        ["shorts", "shorts"], live_day=LIVE_DAY, taken=taken, now=NOW, schedule=MULTI
    )
    assert [_brt(w).strftime("%d %H:%M") for _, _, w in out] == ["02 20:00", "03 12:00"]


def test_times_are_sorted_and_past_slots_skipped():
    schedule = {**MULTI, "shorts": {"times": ["20:00", "12:00"], "start_offset_days": 1}}
    late = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)  # 13:00 BRT on the 2nd
    out = assign_slots(["shorts"], live_day=LIVE_DAY, now=late, schedule=schedule)
    assert _brt(out[0][2]).strftime("%d %H:%M") == "02 20:00"


# Spec 007 RF-07: optional daily cap per format.
CAPPED = {**MULTI, "shorts": {**MULTI["shorts"], "max_per_day": 1}}


def _days(out):
    return [_brt(when).strftime("%d %H:%M") for _, _, when in out]


def test_daily_cap_gives_five_shorts_five_distinct_days():
    out = assign_slots(["shorts"] * 5, live_day=LIVE_DAY, now=NOW, schedule=CAPPED)
    assert _days(out) == ["02 12:00", "03 12:00", "04 12:00", "05 12:00", "06 12:00"]


def test_daily_cap_counts_slots_already_taken_on_that_day():
    taken = [datetime(2026, 12, 2, 23, 0, tzinfo=UTC)]  # 20:00 BRT on the 2nd, a Short time
    out = assign_slots(["shorts"], live_day=LIVE_DAY, taken=taken, now=NOW, schedule=CAPPED)
    assert _days(out) == ["03 12:00"]


def test_daily_cap_ignores_slots_outside_the_format_times():
    taken = [datetime(2026, 12, 2, 20, 0, tzinfo=UTC)]  # 17:00 BRT on the 2nd, the cut time
    out = assign_slots(["shorts", "cuts"], live_day=LIVE_DAY, taken=taken, now=NOW, schedule=CAPPED)
    assert _days(out) == ["02 12:00", "03 17:00"]


def test_daily_cap_keeps_the_later_time_of_a_still_empty_day():
    late = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)  # 13:00 BRT on the 2nd
    out = assign_slots(["shorts", "shorts"], live_day=LIVE_DAY, now=late, schedule=CAPPED)
    assert _days(out) == ["02 20:00", "03 12:00"]


@pytest.mark.parametrize("cap", [0, -1, "1", True, 1.5])
def test_daily_cap_must_be_a_positive_integer(cap):
    schedule = {**MULTI, "shorts": {**MULTI["shorts"], "max_per_day": cap}}
    with pytest.raises(ValueError, match="max_per_day"):
        assign_slots(["shorts"], live_day=LIVE_DAY, now=NOW, schedule=schedule)


# Spec 007 RF-06: what `live finalizada` prepares and publishes comes from the schedule.
def test_post_live_policy_without_the_key_keeps_three_formats_and_old_limit():
    assert post_live_policy(MULTI) == {
        "formats": ("shorts", "cuts", "gameplay"),
        "shorts_per_live": None,
    }


def test_post_live_policy_reads_formats_and_shorts_per_live():
    schedule = {**MULTI, "post_live": {"formats": ["shorts"], "shorts_per_live": 1}}
    assert post_live_policy(schedule) == {"formats": ("shorts",), "shorts_per_live": 1}
    # Each key is optional on its own.
    assert post_live_policy({**MULTI, "post_live": {"formats": ["cuts", "shorts"]}}) == {
        "formats": ("cuts", "shorts"),
        "shorts_per_live": None,
    }
    assert post_live_policy({**MULTI, "post_live": {"shorts_per_live": 2}}) == {
        "formats": ("shorts", "cuts", "gameplay"),
        "shorts_per_live": 2,
    }


@pytest.mark.parametrize(
    "policy",
    [
        {"formats": ["shorts", "lives"]},
        {"formats": []},
        {"formats": "shorts"},
        {"formats": ["shorts"], "shorts_per_live": 0},
        {"formats": ["shorts"], "shorts_per_live": "2"},
        {"formats": ["shorts"], "shorts_per_live": True},
        ["shorts"],
    ],
)
def test_post_live_policy_rejects_unknown_format_and_invalid_values(policy):
    with pytest.raises(ValueError, match="post_live"):
        post_live_policy({**MULTI, "post_live": policy})


def test_shipped_schedule_carries_the_owner_decision_of_2026_12_06():
    """Only Shorts after a live, one per live and one per day (spec 007).

    This pins the real YAML on purpose: an owner order that changes the cadence
    updates the file and this test together.
    """
    assert post_live_policy() == {"formats": ("shorts",), "shorts_per_live": 1}
    schedule = load_schedule()
    assert schedule["shorts"]["max_per_day"] == 1
    out = assign_slots(["shorts"] * 5, live_day=LIVE_DAY, now=NOW, schedule=schedule)
    assert len({_brt(when).date() for _, _, when in out}) == 5
