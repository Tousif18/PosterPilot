"""Unit tests for SecretManagerClient."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from google.api_core.exceptions import PermissionDenied

from posterpilot.clients.secrets_client import (
    DEFAULT_TOKEN_URI,
    EnvGmailSecretProvider,
    SecretManagerClient,
    build_secret_version_name,
)
from posterpilot.exceptions import SecretAccessError


class _FakeSecretManagerAPI:
    def __init__(self, payloads: dict[str, bytes | Exception]) -> None:
        self._payloads = payloads
        self.requested_names: list[str] = []

    def access_secret_version(self, *, request: dict[str, str]) -> Any:
        name = request["name"]
        self.requested_names.append(name)
        value = self._payloads[name]
        if isinstance(value, Exception):
            raise value
        return SimpleNamespace(payload=SimpleNamespace(data=value))


def test_build_secret_version_name_supports_short_and_full_paths() -> None:
    assert (
        build_secret_version_name("my-proj", "gmail-oauth")
        == "projects/my-proj/secrets/gmail-oauth/versions/latest"
    )
    assert (
        build_secret_version_name("my-proj", "projects/other/secrets/gmail")
        == "projects/other/secrets/gmail/versions/latest"
    )
    assert (
        build_secret_version_name("my-proj", "projects/other/secrets/gmail/versions/2")
        == "projects/other/secrets/gmail/versions/2"
    )


def test_fetch_gmail_oauth_secret_parses_valid_json() -> None:
    secret_path = "projects/my-proj/secrets/posterpilot-gmail-oauth/versions/latest"
    api = _FakeSecretManagerAPI(
        {
            secret_path: json.dumps(
                {
                    "client_id": "cid-123",
                    "client_secret": "csec-456",
                    "refresh_token": "rtok-789",
                }
            ).encode("utf-8")
        }
    )
    client = SecretManagerClient(project_id="my-proj", client=api)
    secret = client.fetch_gmail_oauth_secret("posterpilot-gmail-oauth")

    assert secret.client_id == "cid-123"
    assert secret.client_secret == "csec-456"
    assert secret.refresh_token == "rtok-789"
    assert secret.token_uri == DEFAULT_TOKEN_URI


@pytest.mark.parametrize(
    "raw_payload",
    [
        b"not-json",
        b"[]",
        json.dumps({"client_id": "only-id"}).encode("utf-8"),
    ],
)
def test_fetch_gmail_oauth_secret_rejects_malformed_payloads(raw_payload: bytes) -> None:
    secret_path = "projects/my-proj/secrets/bad-secret/versions/latest"
    api = _FakeSecretManagerAPI({secret_path: raw_payload})
    client = SecretManagerClient(project_id="my-proj", client=api)

    with pytest.raises(SecretAccessError):
        client.fetch_gmail_oauth_secret("bad-secret")


def test_fetch_secret_text_wraps_gcp_errors() -> None:
    secret_path = "projects/my-proj/secrets/locked/versions/latest"
    api = _FakeSecretManagerAPI({secret_path: PermissionDenied("access denied")})
    client = SecretManagerClient(project_id="my-proj", client=api)

    with pytest.raises(SecretAccessError, match="Failed to access secret"):
        client.fetch_secret_text("locked")


def test_env_gmail_secret_provider_parses_json_directly() -> None:
    provider = EnvGmailSecretProvider(
        json.dumps(
            {
                "client_id": "cid-env",
                "client_secret": "csec-env",
                "refresh_token": "rtok-env",
            }
        )
    )
    secret = provider.fetch_gmail_oauth_secret("ignored")
    assert secret.client_id == "cid-env"
    assert secret.client_secret == "csec-env"
    assert secret.refresh_token == "rtok-env"
    assert secret.token_uri == DEFAULT_TOKEN_URI

    bad_provider = EnvGmailSecretProvider("{invalid")
    with pytest.raises(SecretAccessError, match="GMAIL_OAUTH_JSON"):
        bad_provider.fetch_gmail_oauth_secret("ignored")
