"""Core domain models for PosterPilot."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum


class DeliveryStatus(str, Enum):
    """Lifecycle status of a single poster delivery attempt."""

    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"


@dataclass(frozen=True)
class EventRecord:
    """Represents one annual event row parsed from Google Sheets."""

    event_id: str
    event_name: str
    mm_dd: str
    poster_filename: str
    recipients: tuple[str, ...]
    subject_template: str | None = None
    body_template: str | None = None
    enabled: bool = True
    row_number: int = 0


@dataclass(frozen=True)
class DeliveryTask:
    """Represents one concrete (event, recipient, date) delivery unit."""

    event: EventRecord
    recipient_email: str
    target_date: date


@dataclass(frozen=True)
class DeliveryRecord:
    """Persisted delivery state stored in Firestore for audit and idempotency."""

    delivery_id: str
    target_date: str
    event_id: str
    event_name: str
    recipient_email: str
    poster_filename: str
    status: DeliveryStatus
    created_at: datetime
    updated_at: datetime
    sent_at: datetime | None = None
    error_message: str | None = None
    gmail_message_id: str | None = None


@dataclass
class RunSummary:
    """Aggregated outcome metrics for a single PosterPilot job execution."""

    target_date: date
    paused: bool = False
    pause_reason: str | None = None
    dry_run: bool = False
    matched_events: int = 0
    total_deliveries: int = 0
    sent_count: int = 0
    skipped_duplicate_count: int = 0
    dry_run_count: int = 0
    failed_count: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def has_failures(self) -> bool:
        """Return True if any delivery failed during this run."""
        return self.failed_count > 0
