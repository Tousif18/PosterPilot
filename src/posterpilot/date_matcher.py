"""Timezone-aware date calculation and MM-DD event matching."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

from posterpilot.exceptions import InvalidDateError
from posterpilot.models import DeliveryTask, EventRecord

_MM_DD_PATTERN = re.compile(r"^(\d{1,2})-(\d{1,2})$")


def get_tomorrow_date(tz_name: str = "Asia/Kolkata", now: datetime | None = None) -> date:
    """Return tomorrow's calendar date in the target timezone.

    Args:
        tz_name: IANA timezone name (defaults to Asia/Kolkata).
        now: Optional reference datetime for deterministic testing. Naive datetimes
            are assumed to be UTC.
    """
    target_tz = ZoneInfo(tz_name)
    if now is None:
        current_local = datetime.now(target_tz)
    else:
        aware_now = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
        current_local = aware_now.astimezone(target_tz)

    return current_local.date() + timedelta(days=1)


def date_to_mm_dd(target_date: date) -> str:
    """Format a date object as zero-padded MM-DD."""
    return target_date.strftime("%m-%d")


def normalize_mm_dd(raw_value: str) -> str:
    """Validate and normalize an annual MM-DD date string.

    Accepts 'MM-DD' or 'M-D' (e.g., '1-5' -> '01-05') and validates calendar
    bounds including leap day '02-29'. Raises InvalidDateError otherwise.
    """
    if raw_value is None:
        raise InvalidDateError("Event date cannot be empty.")

    cleaned = raw_value.strip()
    match = _MM_DD_PATTERN.match(cleaned)
    if not match:
        raise InvalidDateError(f"Invalid MM-DD date format: {raw_value!r}. Expected MM-DD.")

    month = int(match.group(1))
    day = int(match.group(2))

    # Validate against leap year 2024 so 02-29 is accepted as a valid annual date.
    try:
        validated = date(2024, month, day)
    except ValueError as exc:
        raise InvalidDateError(f"Calendar date out of range for MM-DD: {raw_value!r}") from exc

    return validated.strftime("%m-%d")


def find_matching_events(
    events: Iterable[EventRecord],
    target_date: date,
    *,
    include_disabled: bool = False,
) -> list[EventRecord]:
    """Return all events whose normalized MM-DD matches target_date."""
    target_mm_dd = date_to_mm_dd(target_date)
    matches: list[EventRecord] = []
    for event in events:
        if not include_disabled and not event.enabled:
            continue
        if normalize_mm_dd(event.mm_dd) == target_mm_dd:
            matches.append(event)
    return matches


def expand_delivery_tasks(
    events: Iterable[EventRecord],
    target_date: date,
) -> list[DeliveryTask]:
    """Expand matching events into deduplicated (event, recipient, date) tasks."""
    tasks: list[DeliveryTask] = []
    seen_pairs: set[tuple[str, str]] = set()

    for event in events:
        for recipient in event.recipients:
            normalized_recipient = recipient.strip().lower()
            if not normalized_recipient:
                continue
            pair = (event.event_id, normalized_recipient)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            tasks.append(
                DeliveryTask(
                    event=event,
                    recipient_email=normalized_recipient,
                    target_date=target_date,
                )
            )
    return tasks
