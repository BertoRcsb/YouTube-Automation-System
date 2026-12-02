from datetime import UTC, date, datetime, timedelta

from src.application.services.publication_schedule import assign_slots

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
        live_day=LIVE_DAY, now=NOW, schedule=SCHEDULE,
    )
    days = [(kind, _brt(when).strftime("%d %H:%M")) for _, kind, when in out]
    assert days == [
        ("shorts", "02 20:00"), ("shorts", "03 20:00"), ("shorts", "04 20:00"),
        ("cuts", "02 12:00"), ("gameplay", "03 12:00"),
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
        ("shorts", "02 12:00"), ("shorts", "02 20:00"),
        ("shorts", "03 12:00"), ("shorts", "03 20:00"),
        ("shorts", "04 12:00"),
        ("cuts", "02 17:00"), ("gameplay", "03 17:00"),
    ]


def test_taken_noon_moves_to_same_day_evening():
    taken = [datetime(2026, 12, 2, 15, 0, tzinfo=UTC)]  # 12:00 BRT on the 2nd
    out = assign_slots(["shorts", "shorts"], live_day=LIVE_DAY, taken=taken, now=NOW, schedule=MULTI)
    assert [_brt(w).strftime("%d %H:%M") for _, _, w in out] == ["02 20:00", "03 12:00"]


def test_times_are_sorted_and_past_slots_skipped():
    schedule = {**MULTI, "shorts": {"times": ["20:00", "12:00"], "start_offset_days": 1}}
    late = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)  # 13:00 BRT on the 2nd
    out = assign_slots(["shorts"], live_day=LIVE_DAY, now=late, schedule=schedule)
    assert _brt(out[0][2]).strftime("%d %H:%M") == "02 20:00"
