"""CLI / Cloud Run Job entrypoint for PosterPilot."""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import replace

from posterpilot.clients.firestore_repo import FirestoreDeliveryRepository
from posterpilot.clients.gmail_client import GmailClient
from posterpilot.clients.secrets_client import EnvGmailSecretProvider, SecretManagerClient
from posterpilot.clients.sheets_client import GoogleSheetsClient
from posterpilot.clients.storage_client import (
    GCSPosterStorageClient,
    GoogleDrivePosterStorageClient,
    LocalPosterStorageClient,
    PosterStorageReader,
)
from posterpilot.config import Settings
from posterpilot.exceptions import ConfigurationError, PosterPilotError
from posterpilot.logging_config import configure_logging
from posterpilot.orchestrator import PosterPilotOrchestrator

logger = logging.getLogger(__name__)


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser for local testing and Cloud Run Jobs."""
    parser = argparse.ArgumentParser(description="PosterPilot automated poster delivery job.")
    parser.add_argument(
        "--auth-preflight",
        action="store_true",
        help="Refresh Gmail OAuth credentials and exit without sending email or running delivery.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without sending emails or writing Firestore delivery locks.",
    )
    return parser


def _build_storage_reader(settings: Settings) -> PosterStorageReader:
    if settings.poster_storage_backend == "gdrive":
        return GoogleDrivePosterStorageClient(folder_id=settings.gdrive_folder_id)
    if settings.poster_storage_backend == "local":
        return LocalPosterStorageClient(base_dir=settings.poster_local_dir)
    return GCSPosterStorageClient(
        project_id=settings.gcp_project_id,
        bucket_name=settings.gcs_bucket_name,
        prefix=settings.gcs_poster_prefix,
    )


def main(argv: list[str] | None = None) -> int:
    """Execute one PosterPilot job run and return a process exit code."""
    args = build_arg_parser().parse_args(argv)

    try:
        settings = Settings.from_env()
        if args.dry_run:
            settings = replace(settings, dry_run=True)

        configure_logging(level=settings.log_level, use_json=settings.log_json)

        if args.auth_preflight:
            if not settings.gmail_sender_email:
                raise ConfigurationError("GMAIL_SENDER_EMAIL is required for Gmail OAuth preflight.")
            secret_provider = (
                EnvGmailSecretProvider(settings.gmail_oauth_json)
                if settings.gmail_oauth_json
                else SecretManagerClient(project_id=settings.gcp_project_id)
            )
            gmail_client = GmailClient(
                sender_email=settings.gmail_sender_email,
                secret_id=settings.gmail_secret_id,
                secret_provider=secret_provider,
            )
            gmail_client.validate_auth()
            logger.info(
                "Gmail OAuth token refresh succeeded for configured sender %s. No email was sent.",
                settings.gmail_sender_email,
            )
            return 0

        settings.validate_runtime_requirements()

        sheets_client = GoogleSheetsClient(
            spreadsheet_id=settings.google_sheet_id,
            events_range=settings.events_sheet_range,
            settings_range=settings.settings_sheet_range,
        )
        storage_client = _build_storage_reader(settings)
        firestore_repo = FirestoreDeliveryRepository(
            project_id=settings.gcp_project_id,
            collection_name=settings.firestore_collection,
        )
        secret_provider = (
            EnvGmailSecretProvider(settings.gmail_oauth_json)
            if settings.gmail_oauth_json
            else SecretManagerClient(project_id=settings.gcp_project_id)
        )
        gmail_client = GmailClient(
            sender_email=settings.gmail_sender_email,
            secret_id=settings.gmail_secret_id,
            secret_provider=secret_provider,
        )

        orchestrator = PosterPilotOrchestrator(
            settings=settings,
            sheets_reader=sheets_client,
            storage_reader=storage_client,
            delivery_repo=firestore_repo,
            email_sender=gmail_client,
        )
        summary = orchestrator.run()
    except PosterPilotError as exc:
        logging.getLogger(__name__).error("Fatal PosterPilot error: %s", exc)
        return 1
    except Exception:
        logging.getLogger(__name__).exception("Unhandled fatal error in PosterPilot.")
        return 1

    if summary.has_failures and settings.fail_on_partial_error:
        logger.error(
            "PosterPilot finished with %d failure(s).",
            summary.failed_count,
            extra={"failed_count": summary.failed_count},
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
