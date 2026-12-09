"""Google Sheets API client for event metadata and operator pause control."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import google.auth
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from posterpilot.date_matcher import normalize_mm_dd
from posterpilot.exceptions import InvalidDateError, SheetReadError
from posterpilot.models import EventRecord

logger = logging.getLogger(__name__)

SHEETS_READONLY_SCOPES = ("https://www.googleapis.com/auth/spreadsheets.readonly",)

_TRUE_TOKENS = {"1", "true", "yes", "on", "paused", "y"}
_FALSE_TOKENS = {"0", "false", "no", "off", "active", "n", ""}
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")

_PAUSE_KEYS = {"pause_delivery", "delivery_paused", "paused"}
_SETTINGS_HEADER_KEYS = {"setting", "key", "name", "parameter"}


@dataclass(frozen=True)
class SheetEventsResult:
    """Parsed events plus non-fatal per-row validation error messages."""

    events: list[EventRecord] = field(default_factory=list)
    row_errors: list[str] = field(default_factory=list)


class SheetsMetadataReader(Protocol):
    """Contract for reading events and operator pause state from Google Sheets."""

    def is_delivery_paused(self) -> bool:
        """Return True if the operator pause switch in Settings is enabled."""

    def load_events(self) -> SheetEventsResult:
        """Load and validate event metadata rows from the Events sheet."""


def _parse_sheet_bool(raw_value: str | None, *, default: bool, context: str) -> bool:
    if raw_value is None:
        return default
    cleaned = str(raw_value).strip().lower()
    if cleaned in _TRUE_TOKENS:
        return True
    if cleaned in _FALSE_TOKENS:
        return False
    raise ValueError(f"Invalid boolean value {raw_value!r} for {context}")


def _parse_recipients(raw_value: str) -> tuple[str, ...]:
    parts = [part.strip().lower() for part in re.split(r"[,;]", raw_value) if part.strip()]
    if not parts:
        raise ValueError("recipient_email cannot be empty")
    invalid = [email for email in parts if not _EMAIL_PATTERN.match(email)]
    if invalid:
        raise ValueError(f"Invalid recipient email(s): {', '.join(invalid)}")
    # Preserve order while removing duplicates within the same cell.
    return tuple(dict.fromkeys(parts))


def _derive_event_id(event_name: str, mm_dd: str) -> str:
    slug = _SLUG_PATTERN.sub("-", event_name.lower()).strip("-")[:40] or "event"
    return f"{mm_dd}-{slug}"


class GoogleSheetsClient:
    """Reads event metadata and pause switch state from a Google Spreadsheet."""

    def __init__(
        self,
        *,
        spreadsheet_id: str,
        events_range: str = "Events!A:H",
        settings_range: str = "Settings!A:B",
        service: Any | None = None,
    ) -> None:
        self._spreadsheet_id = spreadsheet_id
        self._events_range = events_range
        self._settings_range = settings_range
        self._service = service

    def _get_service(self) -> Any:
        if self._service is None:
            credentials, _ = google.auth.default(scopes=list(SHEETS_READONLY_SCOPES))
            self._service = build(
                "sheets",
                "v4",
                credentials=credentials,
                cache_discovery=False,
            )
        return self._service

    def _fetch_values(self, cell_range: str) -> list[list[str]]:
        try:
            service = self._get_service()
            response = (
                service.spreadsheets()
                .values()
                .get(spreadsheetId=self._spreadsheet_id, range=cell_range)
                .execute()
            )
        except HttpError as exc:
            raise SheetReadError(
                f"Google Sheets API error reading {cell_range!r}: {exc}"
            ) from exc
        except Exception as exc:
            raise SheetReadError(
                f"Failed to read range {cell_range!r} from Google Sheets: {exc}"
            ) from exc

        return response.get("values", [])

    def is_delivery_paused(self) -> bool:
        """Check the Settings tab for a PAUSE_DELIVERY toggle."""
        rows = self._fetch_values(self._settings_range)
        for index, row in enumerate(rows, start=1):
            if not row or not str(row[0]).strip():
                continue
            key = str(row[0]).strip().lower()
            if index == 1 and key in _SETTINGS_HEADER_KEYS:
                continue
            if key in _PAUSE_KEYS:
                raw_val = str(row[1]) if len(row) > 1 else ""
                try:
                    return _parse_sheet_bool(
                        raw_val,
                        default=False,
                        context=f"Settings row {index} ({row[0]})",
                    )
                except ValueError as exc:
                    raise SheetReadError(str(exc)) from exc
        return False

    def load_events(self) -> SheetEventsResult:
        """Read and validate all event rows from the Events tab."""
        rows = self._fetch_values(self._events_range)
        if not rows:
            logger.warning("Events sheet returned no rows.", extra={"range": self._events_range})
            return SheetEventsResult()

        header_map = _build_header_map(rows[0])
        required_headers = {"event_name", "mm_dd", "poster_filename", "recipient_email"}
        missing_headers = sorted(required_headers - set(header_map))
        if missing_headers:
            raise SheetReadError(
                f"Events sheet is missing required header column(s): {', '.join(missing_headers)}"
            )

        events: list[EventRecord] = []
        row_errors: list[str] = []

        for row_number, raw_row in enumerate(rows[1:], start=2):
            if not any(str(cell).strip() for cell in raw_row):
                continue

            try:
                event = _parse_event_row(raw_row, header_map, row_number)
                events.append(event)
            except (ValueError, InvalidDateError) as exc:
                message = f"Sheet row {row_number}: {exc}"
                logger.error(message, extra={"row_number": row_number})
                row_errors.append(message)

        return SheetEventsResult(events=events, row_errors=row_errors)


def _build_header_map(header_row: list[Any]) -> dict[str, int]:
    header_map: dict[str, int] = {}
    for idx, col in enumerate(header_row):
        normalized = str(col).strip().lower().replace(" ", "_")
        if normalized:
            header_map[normalized] = idx
    return header_map


def _cell(row: list[Any], header_map: dict[str, int], column: str) -> str:
    idx = header_map.get(column)
    if idx is None or idx >= len(row):
        return ""
    return str(row[idx]).strip()


def _parse_event_row(
    row: list[Any],
    header_map: dict[str, int],
    row_number: int,
) -> EventRecord:
    event_name = _cell(row, header_map, "event_name")
    if not event_name:
        raise ValueError("event_name cannot be empty")

    raw_date = _cell(row, header_map, "mm_dd")
    mm_dd = normalize_mm_dd(raw_date)

    poster_filename = _cell(row, header_map, "poster_filename")
    if not poster_filename:
        raise ValueError("poster_filename cannot be empty")

    recipients = _parse_recipients(_cell(row, header_map, "recipient_email"))

    raw_event_id = _cell(row, header_map, "event_id")
    event_id = raw_event_id if raw_event_id else _derive_event_id(event_name, mm_dd)

    subject = _cell(row, header_map, "subject") or None
    body = _cell(row, header_map, "body") or None

    raw_enabled = _cell(row, header_map, "enabled")
    enabled = _parse_sheet_bool(
        raw_enabled if raw_enabled else None,
        default=True,
        context=f"row {row_number} enabled",
    )

    return EventRecord(
        event_id=event_id,
        event_name=event_name,
        mm_dd=mm_dd,
        poster_filename=poster_filename,
        recipients=recipients,
        subject_template=subject,
        body_template=body,
        enabled=enabled,
        row_number=row_number,
    )
