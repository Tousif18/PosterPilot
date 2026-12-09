"""Unit tests for configuration loading and validation."""

from __future__ import annotations

import pytest

from posterpilot.config import Settings, parse_bool
from posterpilot.exceptions import ConfigurationError


def test_parse_bool_accepts_expected_values() -> None:
    assert parse_bool("true", field_name="DRY_RUN") is True
    assert parse_bool("YES", field_name="DRY_RUN") is True
    assert parse_bool("1", field_name="DRY_RUN") is True
    assert parse_bool("false", field_name="DRY_RUN") is False
    assert parse_bool("0", field_name="DRY_RUN") is False
    assert parse_bool("", default=True, field_name="DRY_RUN") is False
    assert parse_bool(None, default=True, field_name="DRY_RUN") is True


def test_parse_bool_rejects_invalid_value() -> None:
    with pytest.raises(ConfigurationError, match="DRY_RUN"):
        parse_bool("maybe", field_name="DRY_RUN")


def test_settings_from_env_defaults_and_normalization() -> None:
    settings = Settings.from_env(
        {
            "GCP_PROJECT_ID": " my-proj ",
            "GCS_BUCKET_NAME": "my-bucket",
            "GCS_POSTER_PREFIX": "posters",
            "GOOGLE_SHEET_ID": "sheet-123",
            "GMAIL_SENDER_EMAIL": "rishitaseal1@gmail.com",
            "DRY_RUN": "true",
            "DELIVERY_PAUSED": "false",
            "LOG_LEVEL": "debug",
        }
    )

    assert settings.gcp_project_id == "my-proj"
    assert settings.gcs_poster_prefix == "posters/"
    assert settings.timezone == "Asia/Kolkata"
    assert settings.dry_run is True
    assert settings.delivery_paused is False
    assert settings.log_level == "DEBUG"
    assert settings.events_sheet_range == "Events!A:H"
    assert settings.settings_sheet_range == "Settings!A:B"
    settings.validate_runtime_requirements()


def test_settings_rejects_invalid_timezone() -> None:
    with pytest.raises(ConfigurationError, match="Unknown TIMEZONE"):
        Settings.from_env({"TIMEZONE": "Mars/Olympus"})


def test_settings_rejects_invalid_log_level() -> None:
    with pytest.raises(ConfigurationError, match="Invalid LOG_LEVEL"):
        Settings.from_env({"LOG_LEVEL": "TRACE"})


def test_validate_runtime_requirements_lists_missing_fields() -> None:
    settings = Settings.from_env({})
    with pytest.raises(ConfigurationError, match="GCP_PROJECT_ID"):
        settings.validate_runtime_requirements()


def test_settings_supports_gdrive_and_local_backends_with_env_oauth() -> None:
    gdrive_settings = Settings.from_env(
        {
            "GCP_PROJECT_ID": "free-proj",
            "POSTER_STORAGE_BACKEND": "gdrive",
            "GDRIVE_FOLDER_ID": "folder-123",
            "GOOGLE_SHEET_ID": "sheet-123",
            "GMAIL_SENDER_EMAIL": "rishitaseal1@gmail.com",
            "GMAIL_OAUTH_JSON": '{"client_id":"a","client_secret":"b","refresh_token":"c"}',
        }
    )
    gdrive_settings.validate_runtime_requirements()
    assert gdrive_settings.poster_storage_backend == "gdrive"

    local_settings = Settings.from_env(
        {
            "GCP_PROJECT_ID": "free-proj",
            "POSTER_STORAGE_BACKEND": "local",
            "POSTER_LOCAL_DIR": "posters",
            "GOOGLE_SHEET_ID": "sheet-123",
            "GMAIL_SENDER_EMAIL": "rishitaseal1@gmail.com",
            "GMAIL_OAUTH_JSON": '{"client_id":"a","client_secret":"b","refresh_token":"c"}',
        }
    )
    local_settings.validate_runtime_requirements()
    assert local_settings.poster_storage_backend == "local"


def test_settings_rejects_unknown_storage_backend_or_missing_gdrive_folder() -> None:
    with pytest.raises(ConfigurationError, match="POSTER_STORAGE_BACKEND"):
        Settings.from_env({"POSTER_STORAGE_BACKEND": "s3"})

    missing_folder = Settings.from_env(
        {
            "GCP_PROJECT_ID": "free-proj",
            "POSTER_STORAGE_BACKEND": "gdrive",
            "GOOGLE_SHEET_ID": "sheet-123",
            "GMAIL_SENDER_EMAIL": "rishitaseal1@gmail.com",
        }
    )
    with pytest.raises(ConfigurationError, match="GDRIVE_FOLDER_ID"):
        missing_folder.validate_runtime_requirements()
