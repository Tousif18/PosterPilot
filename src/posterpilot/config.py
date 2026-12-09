"""Application configuration loading and validation."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from posterpilot.exceptions import ConfigurationError

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off", ""}
_STORAGE_BACKENDS = {"gcs", "gdrive", "local"}


def parse_bool(raw_value: str | None, *, default: bool = False, field_name: str = "flag") -> bool:
    """Parse a boolean environment setting strictly."""
    if raw_value is None:
        return default
    normalized = raw_value.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ConfigurationError(
        f"Invalid boolean value for {field_name}: {raw_value!r}. Expected true/false."
    )


def _clean_str(mapping: Mapping[str, str], key: str, default: str = "") -> str:
    value = mapping.get(key, default)
    return value.strip() if value is not None else default


@dataclass(frozen=True)
class Settings:
    """Runtime settings for PosterPilot loaded from environment variables."""

    gcp_project_id: str
    poster_storage_backend: str
    gcs_bucket_name: str
    gcs_poster_prefix: str
    gdrive_folder_id: str
    poster_local_dir: str
    google_sheet_id: str
    events_sheet_range: str
    settings_sheet_range: str
    firestore_collection: str
    gmail_sender_email: str
    gmail_secret_id: str
    gmail_oauth_json: str
    timezone: str
    dry_run: bool
    delivery_paused: bool
    fail_on_partial_error: bool
    log_level: str
    log_json: bool

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Build Settings from the process environment or a supplied mapping."""
        source = os.environ if env is None else env

        timezone_name = _clean_str(source, "TIMEZONE", "Asia/Kolkata") or "Asia/Kolkata"
        try:
            ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise ConfigurationError(f"Unknown TIMEZONE: {timezone_name!r}") from exc

        log_level = (_clean_str(source, "LOG_LEVEL", "INFO") or "INFO").upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ConfigurationError(f"Invalid LOG_LEVEL: {log_level!r}")

        backend = (_clean_str(source, "POSTER_STORAGE_BACKEND", "gcs") or "gcs").lower()
        if backend not in _STORAGE_BACKENDS:
            raise ConfigurationError(
                f"Invalid POSTER_STORAGE_BACKEND: {backend!r}. "
                f"Expected one of: {', '.join(sorted(_STORAGE_BACKENDS))}."
            )

        prefix = _clean_str(source, "GCS_POSTER_PREFIX", "")
        if prefix and not prefix.endswith("/"):
            prefix = f"{prefix}/"

        return cls(
            gcp_project_id=_clean_str(source, "GCP_PROJECT_ID"),
            poster_storage_backend=backend,
            gcs_bucket_name=_clean_str(source, "GCS_BUCKET_NAME"),
            gcs_poster_prefix=prefix,
            gdrive_folder_id=_clean_str(source, "GDRIVE_FOLDER_ID"),
            poster_local_dir=_clean_str(source, "POSTER_LOCAL_DIR", "posters") or "posters",
            google_sheet_id=_clean_str(source, "GOOGLE_SHEET_ID"),
            events_sheet_range=_clean_str(source, "EVENTS_SHEET_RANGE", "Events!A:H") or "Events!A:H",
            settings_sheet_range=_clean_str(source, "SETTINGS_SHEET_RANGE", "Settings!A:B")
            or "Settings!A:B",
            firestore_collection=_clean_str(source, "FIRESTORE_COLLECTION", "poster_deliveries")
            or "poster_deliveries",
            gmail_sender_email=_clean_str(source, "GMAIL_SENDER_EMAIL"),
            gmail_secret_id=_clean_str(source, "GMAIL_SECRET_ID", "posterpilot-gmail-oauth")
            or "posterpilot-gmail-oauth",
            gmail_oauth_json=_clean_str(source, "GMAIL_OAUTH_JSON"),
            timezone=timezone_name,
            dry_run=parse_bool(source.get("DRY_RUN"), default=False, field_name="DRY_RUN"),
            delivery_paused=parse_bool(
                source.get("DELIVERY_PAUSED"), default=False, field_name="DELIVERY_PAUSED"
            ),
            fail_on_partial_error=parse_bool(
                source.get("FAIL_ON_PARTIAL_ERROR"),
                default=True,
                field_name="FAIL_ON_PARTIAL_ERROR",
            ),
            log_level=log_level,
            log_json=parse_bool(source.get("LOG_JSON"), default=False, field_name="LOG_JSON"),
        )

    def validate_runtime_requirements(self) -> None:
        """Verify all resource identifiers required for live execution are set."""
        required_fields: dict[str, str] = {
            "GCP_PROJECT_ID": self.gcp_project_id,
            "GOOGLE_SHEET_ID": self.google_sheet_id,
            "GMAIL_SENDER_EMAIL": self.gmail_sender_email,
        }
        if self.poster_storage_backend == "gcs":
            required_fields["GCS_BUCKET_NAME"] = self.gcs_bucket_name
        elif self.poster_storage_backend == "gdrive":
            required_fields["GDRIVE_FOLDER_ID"] = self.gdrive_folder_id
        elif self.poster_storage_backend == "local":
            required_fields["POSTER_LOCAL_DIR"] = self.poster_local_dir

        if not self.gmail_oauth_json and not self.gmail_secret_id:
            required_fields["GMAIL_OAUTH_JSON or GMAIL_SECRET_ID"] = ""

        missing = [name for name, value in required_fields.items() if not value]
        if missing:
            raise ConfigurationError(
                f"Missing required configuration values: {', '.join(missing)}"
            )
