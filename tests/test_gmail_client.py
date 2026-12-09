"""Unit tests for GmailClient and MIME poster message construction."""

from __future__ import annotations

import base64
from datetime import date
from email import message_from_bytes
from typing import Any

import pytest

from posterpilot.clients.gmail_client import GmailClient, build_poster_email_message
from posterpilot.clients.storage_client import PosterAsset
from posterpilot.exceptions import EmailSendError
from posterpilot.models import EventRecord


class _FakeSendRequest:
    def __init__(self, response: dict[str, Any] | Exception) -> None:
        self._response = response

    def execute(self) -> dict[str, Any]:
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


class _FakeMessagesResource:
    def __init__(self, response: dict[str, Any] | Exception) -> None:
        self._response = response
        self.sent_calls: list[dict[str, Any]] = []

    def send(self, *, userId: str, body: dict[str, Any]) -> _FakeSendRequest:
        self.sent_calls.append({"userId": userId, "body": body})
        return _FakeSendRequest(self._response)


class _FakeUsersResource:
    def __init__(self, messages: _FakeMessagesResource) -> None:
        self._messages = messages

    def messages(self) -> _FakeMessagesResource:
        return self._messages


class _FakeGmailService:
    def __init__(self, response: dict[str, Any] | Exception) -> None:
        self.messages_resource = _FakeMessagesResource(response)

    def users(self) -> _FakeUsersResource:
        return _FakeUsersResource(self.messages_resource)


def _sample_event(*, subject: str | None = None, body: str | None = None) -> EventRecord:
    return EventRecord(
        event_id="human-rights-day",
        event_name="Human Rights Day",
        mm_dd="12-10",
        poster_filename="human_rights.png",
        recipients=("recipient@example.com",),
        subject_template=subject,
        body_template=body,
    )


def _sample_poster() -> PosterAsset:
    return PosterAsset(
        object_name="posters/human_rights.png",
        filename="human_rights.png",
        content=b"\x89PNG\r\n\x1a\nposter-binary",
        content_type="image/png",
    )


def test_build_poster_email_message_includes_attachment_and_template_tokens() -> None:
    event = _sample_event(
        subject="Tomorrow: {event_name} ({target_date})",
        body="Publish {poster_filename} for {mm_dd}. Literal {unknown} stays intact.",
    )
    msg = build_poster_email_message(
        sender_email="rishitaseal1@gmail.com",
        recipient_email="recipient@example.com",
        event=event,
        target_date=date(2026, 12, 10),
        poster=_sample_poster(),
    )

    assert msg["From"] == "rishitaseal1@gmail.com"
    assert msg["To"] == "recipient@example.com"
    assert msg["Subject"] == "Tomorrow: Human Rights Day (2026-12-10)"

    attachments = list(msg.iter_attachments())
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "human_rights.png"
    assert attachments[0].get_content_type() == "image/png"
    assert attachments[0].get_payload(decode=True) == b"\x89PNG\r\n\x1a\nposter-binary"

    body_text = msg.get_body(preferencelist=("plain",)).get_content()
    assert "Publish human_rights.png for 12-10." in body_text
    assert "{unknown}" in body_text


def test_gmail_client_sends_base64url_encoded_message_and_returns_id() -> None:
    service = _FakeGmailService({"id": "gmail-msg-999"})
    client = GmailClient(
        sender_email="rishitaseal1@gmail.com",
        secret_id="unused-when-service-injected",
        service=service,
    )

    msg_id = client.send_poster_email(
        event=_sample_event(),
        recipient_email="editor@example.com",
        target_date=date(2026, 12, 10),
        poster=_sample_poster(),
    )

    assert msg_id == "gmail-msg-999"
    assert len(service.messages_resource.sent_calls) == 1
    sent_call = service.messages_resource.sent_calls[0]
    assert sent_call["userId"] == "me"

    decoded_bytes = base64.urlsafe_b64decode(sent_call["body"]["raw"])
    parsed = message_from_bytes(decoded_bytes)
    assert parsed["To"] == "editor@example.com"
    assert "Human Rights Day" in parsed["Subject"]


def test_gmail_client_wraps_send_errors_as_email_send_error() -> None:
    service = _FakeGmailService(RuntimeError("Quota exceeded"))
    client = GmailClient(
        sender_email="rishitaseal1@gmail.com",
        secret_id="unused",
        service=service,
    )

    with pytest.raises(EmailSendError, match="Quota exceeded"):
        client.send_poster_email(
            event=_sample_event(),
            recipient_email="editor@example.com",
            target_date=date(2026, 12, 10),
            poster=_sample_poster(),
        )
