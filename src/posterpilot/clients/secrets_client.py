"""Google Secret Manager client for retrieving Gmail OAuth2 credentials."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

from google.api_core.exceptions import GoogleAPICallError
from google.cloud import secretmanager

from posterpilot.exceptions import SecretAccessError

DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"


@dataclass(frozen=True)
class GmailOAuthSecret:
    """OAuth2 credentials payload stored in Google Secret Manager."""

    client_id: str
    client_secret: str
    refresh_token: str
    token_uri: str = DEFAULT_TOKEN_URI


class GmailSecretProvider(Protocol):
    """Contract for fetching Gmail OAuth credentials."""

    def fetch_gmail_oauth_secret(self, secret_id: str) -> GmailOAuthSecret:
        """Fetch and validate Gmail OAuth2 credentials from secret storage."""


def build_secret_version_name(project_id: str, secret_id: str, version: str = "latest") -> str:
    """Normalize a secret ID or full resource path into a Secret Manager version path."""
    cleaned = secret_id.strip()
    if not cleaned:
        raise SecretAccessError("Secret ID cannot be empty.")
    if cleaned.startswith("projects/"):
        if "/versions/" in cleaned:
            return cleaned
        return f"{cleaned}/versions/{version}"
    return f"projects/{project_id}/secrets/{cleaned}/versions/{version}"


def parse_gmail_oauth_json(raw_text: str, *, source_label: str = "secret") -> GmailOAuthSecret:
    """Parse and validate a Gmail OAuth2 JSON payload."""
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise SecretAccessError(
            f"{source_label} does not contain valid JSON: {exc}"
        ) from exc

    if not isinstance(payload, dict):
        raise SecretAccessError(f"{source_label} JSON payload must be an object.")

    required_keys = ("client_id", "client_secret", "refresh_token")
    missing = [k for k in required_keys if not str(payload.get(k, "")).strip()]
    if missing:
        raise SecretAccessError(
            f"{source_label} is missing required field(s): {', '.join(missing)}"
        )

    token_uri = str(payload.get("token_uri") or DEFAULT_TOKEN_URI).strip()
    return GmailOAuthSecret(
        client_id=str(payload["client_id"]).strip(),
        client_secret=str(payload["client_secret"]).strip(),
        refresh_token=str(payload["refresh_token"]).strip(),
        token_uri=token_uri or DEFAULT_TOKEN_URI,
    )


class EnvGmailSecretProvider:
    """Reads Gmail OAuth2 credentials directly from an environment JSON string (e.g. GitHub Secret)."""

    def __init__(self, raw_json: str) -> None:
        self._raw_json = raw_json

    def fetch_gmail_oauth_secret(self, secret_id: str) -> GmailOAuthSecret:
        """Parse and validate Gmail OAuth2 credentials from environment configuration."""
        _ = secret_id
        return parse_gmail_oauth_json(self._raw_json, source_label="GMAIL_OAUTH_JSON")


class SecretManagerClient:
    """Retrieves application secrets from Google Cloud Secret Manager."""

    def __init__(
        self,
        *,
        project_id: str,
        client: Any | None = None,
    ) -> None:
        self._project_id = project_id
        self._client = (
            client if client is not None else secretmanager.SecretManagerServiceClient()
        )

    def fetch_secret_text(self, secret_id: str, version: str = "latest") -> str:
        """Read the UTF-8 string payload of a Secret Manager secret version."""
        name = build_secret_version_name(self._project_id, secret_id, version=version)
        try:
            response = self._client.access_secret_version(request={"name": name})
            return response.payload.data.decode("utf-8")
        except GoogleAPICallError as exc:
            raise SecretAccessError(
                f"Failed to access secret {name!r} from Secret Manager: {exc}"
            ) from exc
        except Exception as exc:
            raise SecretAccessError(
                f"Unexpected error reading secret {name!r}: {exc}"
            ) from exc

    def fetch_gmail_oauth_secret(self, secret_id: str) -> GmailOAuthSecret:
        """Parse and validate the Gmail OAuth JSON stored in Secret Manager."""
        raw_text = self.fetch_secret_text(secret_id)
        return parse_gmail_oauth_json(raw_text, source_label=f"Secret {secret_id!r}")
