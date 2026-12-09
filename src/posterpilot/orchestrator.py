"""Core workflow orchestration for PosterPilot."""

from __future__ import annotations

import logging
from datetime import datetime

from posterpilot.clients.firestore_repo import DeliveryRepository
from posterpilot.clients.gmail_client import EmailSender
from posterpilot.clients.sheets_client import SheetsMetadataReader
from posterpilot.clients.storage_client import PosterAsset, PosterStorageReader
from posterpilot.config import Settings
from posterpilot.date_matcher import expand_delivery_tasks, find_matching_events, get_tomorrow_date
from posterpilot.models import DeliveryTask, RunSummary

logger = logging.getLogger(__name__)


class PosterPilotOrchestrator:
    """Coordinates pause checks, date matching, idempotency, storage fetch, and email delivery."""

    def __init__(
        self,
        *,
        settings: Settings,
        sheets_reader: SheetsMetadataReader,
        storage_reader: PosterStorageReader,
        delivery_repo: DeliveryRepository,
        email_sender: EmailSender,
    ) -> None:
        self._settings = settings
        self._sheets_reader = sheets_reader
        self._storage_reader = storage_reader
        self._delivery_repo = delivery_repo
        self._email_sender = email_sender

    def run(self, *, now: datetime | None = None) -> RunSummary:
        """Execute one daily check-and-deliver cycle."""
        target_date = get_tomorrow_date(self._settings.timezone, now=now)
        summary = RunSummary(target_date=target_date, dry_run=self._settings.dry_run)

        logger.info(
            "Starting PosterPilot run",
            extra={
                "target_date": target_date.isoformat(),
                "timezone": self._settings.timezone,
                "dry_run": self._settings.dry_run,
            },
        )

        if self._settings.delivery_paused:
            summary.paused = True
            summary.pause_reason = "DELIVERY_PAUSED environment flag is enabled."
            logger.warning(summary.pause_reason)
            return summary

        if self._sheets_reader.is_delivery_paused():
            summary.paused = True
            summary.pause_reason = "Google Sheet Settings PAUSE_DELIVERY switch is enabled."
            logger.warning(summary.pause_reason)
            return summary

        load_result = self._sheets_reader.load_events()
        if load_result.row_errors:
            summary.errors.extend(load_result.row_errors)
            summary.failed_count += len(load_result.row_errors)

        matching_events = find_matching_events(load_result.events, target_date)
        summary.matched_events = len(matching_events)
        tasks = expand_delivery_tasks(matching_events, target_date)
        summary.total_deliveries = len(tasks)

        if not tasks:
            logger.info(
                "No scheduled poster deliveries found for tomorrow.",
                extra={"target_date": target_date.isoformat()},
            )
            return summary

        poster_cache: dict[str, PosterAsset | Exception] = {}
        for task in tasks:
            if self._settings.dry_run:
                self._process_dry_run_task(task, summary, poster_cache)
            else:
                self._process_live_task(task, summary, poster_cache)

        logger.info(
            "Completed PosterPilot run",
            extra={
                "target_date": target_date.isoformat(),
                "matched_events": summary.matched_events,
                "total_deliveries": summary.total_deliveries,
                "sent_count": summary.sent_count,
                "skipped_duplicate_count": summary.skipped_duplicate_count,
                "dry_run_count": summary.dry_run_count,
                "failed_count": summary.failed_count,
            },
        )
        return summary

    def _get_poster_cached(
        self,
        poster_filename: str,
        cache: dict[str, PosterAsset | Exception],
    ) -> PosterAsset:
        if poster_filename not in cache:
            try:
                cache[poster_filename] = self._storage_reader.fetch_poster(poster_filename)
            except Exception as exc:
                cache[poster_filename] = exc

        cached = cache[poster_filename]
        if isinstance(cached, Exception):
            raise cached
        return cached

    def _process_dry_run_task(
        self,
        task: DeliveryTask,
        summary: RunSummary,
        poster_cache: dict[str, PosterAsset | Exception],
    ) -> None:
        try:
            if self._delivery_repo.has_been_sent(task):
                summary.skipped_duplicate_count += 1
                logger.info(
                    "[DRY-RUN] Skipping already delivered poster",
                    extra={
                        "event_id": task.event.event_id,
                        "recipient": task.recipient_email,
                        "target_date": task.target_date.isoformat(),
                    },
                )
                return

            poster = self._get_poster_cached(task.event.poster_filename, poster_cache)
            summary.dry_run_count += 1
            logger.info(
                "[DRY-RUN] Would send poster email",
                extra={
                    "event_id": task.event.event_id,
                    "event_name": task.event.event_name,
                    "recipient": task.recipient_email,
                    "poster_object": poster.object_name,
                    "size_bytes": poster.size_bytes,
                },
            )
        except Exception as exc:
            message = (
                f"[DRY-RUN] Validation failed for event={task.event.event_id}, "
                f"recipient={task.recipient_email}: {exc}"
            )
            logger.error(message)
            summary.errors.append(message)
            summary.failed_count += 1

    def _process_live_task(
        self,
        task: DeliveryTask,
        summary: RunSummary,
        poster_cache: dict[str, PosterAsset | Exception],
    ) -> None:
        claim = self._delivery_repo.claim_delivery(task)
        if not claim.acquired:
            summary.skipped_duplicate_count += 1
            logger.info(
                "Skipping duplicate or in-progress delivery",
                extra={
                    "delivery_id": claim.delivery_id,
                    "reason": claim.reason,
                    "event_id": task.event.event_id,
                    "recipient": task.recipient_email,
                },
            )
            return

        try:
            poster = self._get_poster_cached(task.event.poster_filename, poster_cache)
            message_id = self._email_sender.send_poster_email(
                event=task.event,
                recipient_email=task.recipient_email,
                target_date=task.target_date,
                poster=poster,
            )
            self._delivery_repo.mark_sent(task, gmail_message_id=message_id)
            summary.sent_count += 1
            logger.info(
                "Delivered poster email successfully",
                extra={
                    "delivery_id": claim.delivery_id,
                    "event_id": task.event.event_id,
                    "recipient": task.recipient_email,
                    "gmail_message_id": message_id,
                },
            )
        except Exception as exc:
            error_text = str(exc)
            message = (
                f"Delivery failed for event={task.event.event_id}, "
                f"recipient={task.recipient_email}: {error_text}"
            )
            logger.error(message, extra={"delivery_id": claim.delivery_id})
            summary.errors.append(message)
            summary.failed_count += 1
            try:
                self._delivery_repo.mark_failed(task, error_message=error_text)
            except Exception as repo_exc:
                logger.exception(
                    "Failed to record FAILED status in Firestore",
                    extra={"delivery_id": claim.delivery_id, "error": str(repo_exc)},
                )
