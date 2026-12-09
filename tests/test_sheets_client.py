"""Unit tests for GoogleSheetsClient."""

from __future__ import annotations

from typing import Any

import pytest

from posterpilot.clients.sheets_client import GoogleSheetsClient
from posterpilot.exceptions import SheetReadError


class _FakeExecute:
    def __init__(self, payload: dict[str, Any] | Exception) -> None:
        self._payload = payload

    def execute(self) -> dict[str, Any]:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeValuesResource:
    def __init__(self, responses: dict[str, dict[str, Any] | Exception]) -> None:
        self._responses = responses

    def get(self, *, spreadsheetId: str, range: str) -> _FakeExecute:
        _ = spreadsheetId
        if range not in self._responses:
            return _FakeExecute({"values": []})
        return _FakeExecute(self._responses[range])


class _FakeSpreadsheetsResource:
    def __init__(self, responses: dict[str, dict[str, Any] | Exception]) -> None:
        self._responses = responses

    def values(self) -> _FakeValuesResource:
        return _FakeValuesResource(self._responses)


class _FakeSheetsService:
    def __init__(self, responses: dict[str, dict[str, Any] | Exception]) -> None:
        self._responses = responses

    def spreadsheets(self) -> _FakeSpreadsheetsResource:
        return _FakeSpreadsheetsResource(self._responses)


def test_is_delivery_paused_reads_settings_tab() -> None:
    service = _FakeSheetsService(
        {
            "Settings!A:B": {
                "values": [
                    ["Setting", "Value"],
                    ["PAUSE_DELIVERY", "YES"],
                ]
            }
        }
    )
    client = GoogleSheetsClient(spreadsheet_id="sheet-1", service=service)
    assert client.is_delivery_paused() is True


def test_is_delivery_paused_defaults_false_when_missing_or_false() -> None:
    service = _FakeSheetsService(
        {
            "Settings!A:B": {
                "values": [
                    ["Setting", "Value"],
                    ["PAUSE_DELIVERY", "FALSE"],
                ]
            }
        }
    )
    client = GoogleSheetsClient(spreadsheet_id="sheet-1", service=service)
    assert client.is_delivery_paused() is False

    empty_client = GoogleSheetsClient(spreadsheet_id="sheet-1", service=_FakeSheetsService({}))
    assert empty_client.is_delivery_paused() is False


def test_is_delivery_paused_rejects_unrecognized_value() -> None:
    service = _FakeSheetsService(
        {
            "Settings!A:B": {
                "values": [
                    ["PAUSE_DELIVERY", "SOMETIMES"],
                ]
            }
        }
    )
    client = GoogleSheetsClient(spreadsheet_id="sheet-1", service=service)
    with pytest.raises(SheetReadError, match="PAUSE_DELIVERY"):
        client.is_delivery_paused()


def test_load_events_parses_valid_rows_and_multiple_recipients() -> None:
    service = _FakeSheetsService(
        {
            "Events!A:H": {
                "values": [
                    [
                        "event_id",
                        "event_name",
                        "mm_dd",
                        "poster_filename",
                        "recipient_email",
                        "subject",
                        "body",
                        "enabled",
                    ],
                    [
                        "human-rights-day",
                        "Human Rights Day",
                        "12-10",
                        "human_rights.png",
                        "Alice@Example.com, bob@example.com; alice@example.com",
                        "Poster for {event_name}",
                        "Please publish tomorrow.",
                        "TRUE",
                    ],
                    [
                        "",
                        "Republic Day",
                        "1-26",
                        "republic_day.jpg",
                        "team@example.com",
                        "",
                        "",
                        "FALSE",
                    ],
                ]
            }
        }
    )
    client = GoogleSheetsClient(spreadsheet_id="sheet-1", service=service)
    result = client.load_events()

    assert result.row_errors == []
    assert len(result.events) == 2

    first = result.events[0]
    assert first.event_id == "human-rights-day"
    assert first.mm_dd == "12-10"
    assert first.recipients == ("alice@example.com", "bob@example.com")
    assert first.enabled is True

    second = result.events[1]
    assert second.event_id == "01-26-republic-day"
    assert second.mm_dd == "01-26"
    assert second.enabled is False


def test_load_events_collects_row_errors_without_dropping_valid_rows() -> None:
    service = _FakeSheetsService(
        {
            "Events!A:H": {
                "values": [
                    ["event_id", "event_name", "mm_dd", "poster_filename", "recipient_email"],
                    ["good-row", "Good Event", "12-10", "good.png", "ok@example.com"],
                    ["bad-date", "Bad Date", "13-45", "bad.png", "ok@example.com"],
                    ["bad-email", "Bad Email", "12-10", "bad2.png", "not-an-email"],
                ]
            }
        }
    )
    client = GoogleSheetsClient(spreadsheet_id="sheet-1", service=service)
    result = client.load_events()

    assert len(result.events) == 1
    assert result.events[0].event_id == "good-row"
    assert len(result.row_errors) == 2
    assert "Sheet row 3" in result.row_errors[0]
    assert "Sheet row 4" in result.row_errors[1]


def test_load_events_raises_when_required_headers_missing() -> None:
    service = _FakeSheetsService(
        {
            "Events!A:H": {
                "values": [
                    ["event_name", "mm_dd"],
                ]
            }
        }
    )
    client = GoogleSheetsClient(spreadsheet_id="sheet-1", service=service)
    with pytest.raises(SheetReadError, match="missing required header"):
        client.load_events()


def test_sheets_api_failure_raises_sheet_read_error() -> None:
    service = _FakeSheetsService({"Events!A:H": RuntimeError("network timeout")})
    client = GoogleSheetsClient(spreadsheet_id="sheet-1", service=service)
    with pytest.raises(SheetReadError, match="network timeout"):
        client.load_events()
