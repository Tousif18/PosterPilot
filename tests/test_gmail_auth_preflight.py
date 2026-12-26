"""Tests for the non-sending Gmail OAuth preflight."""

from __future__ import annotations

from posterpilot.clients import gmail_client
from posterpilot.clients.secrets_client import GmailOAuthSecret
from posterpilot.clients.gmail_client import GmailClient


class _SecretProvider:
    def fetch_gmail_oauth_secret(self, secret_id: str) -> GmailOAuthSecret:
        assert secret_id == "posterpilot-gmail-oauth"
        return GmailOAuthSecret(
            client_id="client-id",
            client_secret="client-secret",
            refresh_token="refresh-token",
        )


def test_validate_auth_refreshes_credentials_without_sending(monkeypatch) -> None:
    calls: list[str] = []

    class _Credentials:
        def __init__(self, **kwargs) -> None:
            assert kwargs["refresh_token"] == "refresh-token"
            assert kwargs["scopes"] == [gmail_client.GMAIL_SEND_SCOPES[0]]

        def refresh(self, request) -> None:
            calls.append("refresh")

    def fake_build(*args, **kwargs):
        calls.append("build")
        return object()

    monkeypatch.setattr(gmail_client, "Credentials", _Credentials)
    monkeypatch.setattr(gmail_client, "Request", lambda: object())
    monkeypatch.setattr(gmail_client, "build", fake_build)

    client = GmailClient(
        sender_email="sender@example.com",
        secret_id="posterpilot-gmail-oauth",
        secret_provider=_SecretProvider(),
    )

    client.validate_auth()

    assert calls == ["refresh", "build"]
