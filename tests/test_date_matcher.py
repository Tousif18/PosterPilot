"""Unit tests for Asia/Kolkata date calculation and MM-DD event matching."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from posterpilot.date_matcher import (
    date_to_mm_dd,
    expand_delivery_tasks,
    find_matching_events,
    get_tomorrow_date,
    normalize_mm_dd,
)
from posterpilot.exceptions import InvalidDateError
from posterpilot.models import EventRecord


def _make_event(
    event_id: str,
    mm_dd: str,
    recipients: tuple[str, ...] = ("editor@example.com",),
    enabled: bool = True,
) -> EventRecord:
    return EventRecord(
        event_id=event_id,
        event_name=f"Event {event_id}",
        mm_dd=mm_dd,
        poster_filename=f"{event_id}.png",
        recipients=recipients,
        enabled=enabled,
        row_number=2,
    )


def test_get_tomorrow_date_at_10pm_ist() -> None:
    # 2026-12-09 22:00:00 IST == 2026-12-09 16:30:00 UTC
    utc_time = datetime(2026, 12, 9, 16, 30, 0, tzinfo=timezone.utc)
    assert get_tomorrow_date("Asia/Kolkata", now=utc_time) == date(2026, 12, 10)


def test_get_tomorrow_date_across_utc_vs_ist_midnight_boundary() -> None:
    # 2026-12-09 19:00:00 UTC == 2026-12-10 00:30:00 IST -> tomorrow in IST is Dec 11
    utc_time = datetime(2026, 12, 9, 19, 0, 0, tzinfo=timezone.utc)
    assert get_tomorrow_date("Asia/Kolkata", now=utc_time) == date(2026, 12, 11)


def test_get_tomorrow_date_year_rollover() -> None:
    ist = ZoneInfo("Asia/Kolkata")
    new_years_eve = datetime(2026, 12, 31, 22, 0, 0, tzinfo=ist)
    assert get_tomorrow_date("Asia/Kolkata", now=new_years_eve) == date(2027, 1, 1)


def test_get_tomorrow_date_leap_day_handling() -> None:
    ist = ZoneInfo("Asia/Kolkata")
    assert get_tomorrow_date("Asia/Kolkata", now=datetime(2024, 2, 28, 22, 0, tzinfo=ist)) == date(
        2024, 2, 29
    )
    assert get_tomorrow_date("Asia/Kolkata", now=datetime(2025, 2, 28, 22, 0, tzinfo=ist)) == date(
        2025, 3, 1
    )


def test_normalize_mm_dd_valid_formats() -> None:
    assert normalize_mm_dd("01-26") == "01-26"
    assert normalize_mm_dd(" 1-5 ") == "01-05"
    assert normalize_mm_dd("02-29") == "02-29"
    assert date_to_mm_dd(date(2026, 12, 10)) == "12-10"


@pytest.mark.parametrize("bad_date", ["", "2026-12-10", "13-01", "02-30", "04-31", "12/10", "abc"])
def test_normalize_mm_dd_rejects_invalid_dates(bad_date: str) -> None:
    with pytest.raises(InvalidDateError):
        normalize_mm_dd(bad_date)


def test_find_matching_events_filters_by_date_and_enabled() -> None:
    events = [
        _make_event("human-rights-day", "12-10", enabled=True),
        _make_event("extra-event", "12-10", enabled=True),
        _make_event("disabled-event", "12-10", enabled=False),
        _make_event("other-day", "12-11", enabled=True),
    ]

    matches = find_matching_events(events, date(2026, 12, 10))
    assert [e.event_id for e in matches] == ["human-rights-day", "extra-event"]


def test_expand_delivery_tasks_supports_multiple_recipients_and_deduplicates() -> None:
    events = [
        _make_event(
            "diwali",
            "11-08",
            recipients=("Alice@example.com", "bob@example.com", "alice@example.com"),
        ),
        _make_event("festival-2", "11-08", recipients=("alice@example.com",)),
    ]

    tasks = expand_delivery_tasks(events, date(2026, 11, 8))
    assert [(t.event.event_id, t.recipient_email, t.target_date) for t in tasks] == [
        ("diwali", "alice@example.com", date(2026, 11, 8)),
        ("diwali", "bob@example.com", date(2026, 11, 8)),
        ("festival-2", "alice@example.com", date(2026, 11, 8)),
    ]
