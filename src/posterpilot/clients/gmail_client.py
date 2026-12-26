"""Gmail API client for sending poster emails with image attachments."""

from __future__ import annotations

import base64
from datetime import date
from email.message import EmailMessage
from typing import Any, Protocol

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from posterpilot.clients.secrets_client import GmailOAuthSecret, GmailSecretProvider
from posterpilot.clients.storage_client import PosterAsset
from posterpilot.exceptions import EmailSendError
from posterpilot.models import EventRecord

GMAIL_SEND_SCOPES = ("https://www.googleapis.com/auth/gmail.send",)


class EmailSender(Protocol):
    """Contract for sending a poster email to a recipient."""

    def validate_auth(self) -> None:
        """Refresh Gmail OAuth credentials and initialize the API client without sending."""
        self._get_service()

    def send_poster_email(
        self,
        *,
        event: EventRecord,
        recipient_email: str,
        target_date: date,
        poster: PosterAsset,
    ) -> str:
        """Send an email with the poster attached and return the provider message ID."""


def render_template(
    template: str,
    *,
    event: EventRecord,
    target_date: date,
) -> str:
    """Safely substitute supported placeholders without failing on literal braces."""
    replacements = {
        "{event_id}": event.event_id,
        "{event_name}": event.event_name,
        "{target_date}": target_date.isoformat(),
        "{mm_dd}": event.mm_dd,
        "{poster_filename}": event.poster_filename,
    }
    rendered = template
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)
    return rendered


def build_poster_email_message(
    *,
    sender_email: str,
    recipient_email: str,
    event: EventRecord,
    target_date: date,
    poster: PosterAsset,
) -> EmailMessage:
    """Construct a MIME EmailMessage with the poster binary attached."""
    subject = (
        render_template(event.subject_template, event=event, target_date=target_date)
        if event.subject_template
        else f"PosterPilot: {event.event_name} ({target_date.isoformat()})"
    )
    body = (
        render_template(event.body_template, event=event, target_date=target_date)
        if event.body_template
        else (
            f"Hello,\n\n"
            f"Please find attached the poster for tomorrow's event: "
            f"{event.event_name} ({target_date.isoformat()}).\n\n"
            f"This poster is ready for manual publishing.\n\n"
            f"— PosterPilot"
        )
    )

    msg = EmailMessage()
    msg["From"] = sender_email
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg.set_content(body)

    if "/" in poster.content_type:
        maintype, subtype = poster.content_type.split("/", 1)
    else:
        maintype, subtype = "application", "octet-stream"

    msg.add_attachment(
        poster.content,
        maintype=maintype,
        subtype=subtype,
        filename=poster.filename,
    )
    return msg


class GmailClient:
    """Sends poster emails through the Gmail API using Secret Manager OAuth2 credentials."""

    def __init__(
        self,
        *,
        sender_email: str,
        secret_id: str,
        secret_provider: GmailSecretProvider | None = None,
        service: Any | None = None,
    ) -> None:
        self._sender_email = sender_email
        self._secret_id = secret_id
        self._secret_provider = secret_provider
        self._service = service

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service

        if self._secret_provider is None:
            raise EmailSendError("GmailClient requires a secret_provider when service is not set.")

        oauth_secret: GmailOAuthSecret = self._secret_provider.fetch_gmail_oauth_secret(
            self._secret_id
        )
        credentials = Credentials(
            token=None,
            refresh_token=oauth_secret.refresh_token,
            token_uri=oauth_secret.token_uri,
            client_id=oauth_secret.client_id,
            client_secret=oauth_secret.client_secret,
            scopes=list(GMAIL_SEND_SCOPES),
        )
        try:
            credentials.refresh(Request())
        except RefreshError as exc:
            raise EmailSendError(
                f"Failed to refresh Gmail OAuth2 access token: {exc}"
            ) from exc

        self._service = build(
            "gmail",
            "v1",
            credentials=credentials,
            cache_discovery=False,
        )
        return self._service

    def send_poster_email(
        self,
        *,
        event: EventRecord,
        recipient_email: str,
        target_date: date,
        poster: PosterAsset,
    ) -> str:
        """Send an email with the poster attached via Gmail API and return message ID."""
        message = build_poster_email_message(
            sender_email=self._sender_email,
            recipient_email=recipient_email,
            event=event,
            target_date=target_date,
            poster=poster,
        )
        raw_encoded = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")

        try:
            service = self._get_service()
            response = (
                service.users()
                .messages()
                .send(userId="me", body={"raw": raw_encoded})
                .execute()
            )
        except EmailSendError:
            raise
        except HttpError as exc:
            raise EmailSendError(
                f"Gmail API HTTP error sending to {recipient_email}: {exc}"
            ) from exc
        except Exception as exc:
            raise EmailSendError(
                f"Unexpected error sending Gmail message to {recipient_email}: {exc}"
            ) from exc

        return str(response.get("id", ""))
