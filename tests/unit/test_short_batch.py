from datetime import date

from src.application.services.short_batch import build_schedule


def test_build_schedule_is_three_per_day_in_sao_paulo() -> None:
    slots = build_schedule(date(2026, 11, 2), count=6)
    assert slots == [
        "2026-11-02T12:00:00-03:00",
        "2026-11-02T17:00:00-03:00",
        "2026-11-02T19:30:00-03:00",
        "2026-11-03T12:00:00-03:00",
        "2026-11-03T17:00:00-03:00",
        "2026-11-03T19:30:00-03:00",
    ]


def test_build_schedule_default_is_30_items():
    """Test that default schedule generates 30 slots."""
    slots = build_schedule(date(2026, 11, 2))
    assert len(slots) == 30


def test_build_schedule_count_parameter():
    """Test that count parameter controls slot count."""
    for count in [3, 10, 30, 60]:
        slots = build_schedule(date(2026, 11, 2), count=count)
        assert len(slots) == count
