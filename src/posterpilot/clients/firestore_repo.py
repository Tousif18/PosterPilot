"""Firestore repository for delivery history and atomic duplicate prevention."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Protocol

from google.api_core.exceptions import GoogleAPICallError
from google.cloud import firestore

from posterpilot.exceptions import DeliveryStateError
from posterpilot.models import DeliveryRecord, DeliveryStatus, DeliveryTask

_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def build_delivery_id(target_date: str, event_id: str, recipient_email: str) -> str:
    """Build a deterministic, Firestore-safe document ID for (date, event, recipient)."""
    normalized_email = recipient_email.strip().lower()
    normalized_event = event_id.strip()
    slug = _SLUG_PATTERN.sub("-", normalized_event.lower()).strip("-")[:40] or "event"
    digest = hashlib.sha256(
        f"{target_date}|{normalized_event}|{normalized_email}".encode("utf-8")
    ).hexdigest()[:12]
    return f"{target_date}__{slug}__{digest}"


@dataclass(frozen=True)
class ClaimResult:
    """Result of attempting to claim a delivery slot in Firestore."""

    acquired: bool
    delivery_id: str
    reason: str | None = None
    existing_record: DeliveryRecord | None = None


class DeliveryRepository(Protocol):
    """Persistence contract for delivery idempotency and status tracking."""

    def has_been_sent(self, task: DeliveryTask) -> bool:
        """Return True if this task was already marked SENT."""

    def claim_delivery(self, task: DeliveryTask) -> ClaimResult:
        """Atomically claim a delivery task unless already SENT or actively PENDING."""

    def mark_sent(self, task: DeliveryTask, *, gmail_message_id: str | None = None) -> None:
        """Record a completed delivery with timestamp."""

    def mark_failed(self, task: DeliveryTask, *, error_message: str) -> None:
        """Record a failed delivery attempt with error details."""


def _parse_record(doc_id: str, data: dict[str, Any]) -> DeliveryRecord:
    raw_status = str(data.get("status", DeliveryStatus.PENDING.value))
    try:
        status = DeliveryStatus(raw_status)
    except ValueError as exc:
        raise DeliveryStateError(
            f"Corrupted delivery status {raw_status!r} in document {doc_id}"
        ) from exc

    return DeliveryRecord(
        delivery_id=doc_id,
        target_date=str(data.get("target_date", "")),
        event_id=str(data.get("event_id", "")),
        event_name=str(data.get("event_name", "")),
        recipient_email=str(data.get("recipient_email", "")),
        poster_filename=str(data.get("poster_filename", "")),
        status=status,
        created_at=data["created_at"],
        updated_at=data["updated_at"],
        sent_at=data.get("sent_at"),
        error_message=data.get("error_message"),
        gmail_message_id=data.get("gmail_message_id"),
    )


class FirestoreDeliveryRepository:
    """Firestore-backed delivery history and duplicate-prevention store."""

    def __init__(
        self,
        *,
        project_id: str,
        collection_name: str = "poster_deliveries",
        client: Any | None = None,
        stale_pending_seconds: int = 900,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._collection_name = collection_name
        self._stale_pending_delta = timedelta(seconds=stale_pending_seconds)
        self._clock = clock
        self._client = (
            client if client is not None else firestore.Client(project=project_id)
        )

    def _doc_ref(self, task: DeliveryTask) -> tuple[str, Any]:
        target_date_str = task.target_date.isoformat()
        delivery_id = build_delivery_id(
            target_date_str,
            task.event.event_id,
            task.recipient_email,
        )
        ref = self._client.collection(self._collection_name).document(delivery_id)
        return delivery_id, ref

    def has_been_sent(self, task: DeliveryTask) -> bool:
        """Read-only check used by dry-run mode without mutating Firestore."""
        delivery_id, ref = self._doc_ref(task)
        try:
            snapshot = ref.get()
        except GoogleAPICallError as exc:
            raise DeliveryStateError(
                f"Failed to read delivery record {delivery_id} from Firestore: {exc}"
            ) from exc

        if not snapshot.exists:
            return False
        data = snapshot.to_dict() or {}
        return data.get("status") == DeliveryStatus.SENT.value

    def claim_delivery(self, task: DeliveryTask) -> ClaimResult:
        """Atomically claim a delivery slot in a Firestore transaction.

        - New document: creates PENDING and acquires lock.
        - Existing SENT: refuses acquisition (duplicate prevention).
        - Existing FAILED: re-acquires as PENDING for retry.
        - Existing PENDING: refuses acquisition unless stale beyond stale_pending_seconds.
        """
        delivery_id, ref = self._doc_ref(task)
        now = self._clock()

        @firestore.transactional
        def _txn_claim(transaction: Any) -> ClaimResult:
            snapshot = ref.get(transaction=transaction)
            if not snapshot.exists:
                payload = {
                    "target_date": task.target_date.isoformat(),
                    "event_id": task.event.event_id,
                    "event_name": task.event.event_name,
                    "recipient_email": task.recipient_email.strip().lower(),
                    "poster_filename": task.event.poster_filename,
                    "status": DeliveryStatus.PENDING.value,
                    "attempt_count": 1,
                    "created_at": now,
                    "updated_at": now,
                    "sent_at": None,
                    "error_message": None,
                    "gmail_message_id": None,
                }
                transaction.set(ref, payload)
                return ClaimResult(acquired=True, delivery_id=delivery_id)

            data = snapshot.to_dict() or {}
            record = _parse_record(delivery_id, data)

            if record.status == DeliveryStatus.SENT:
                return ClaimResult(
                    acquired=False,
                    delivery_id=delivery_id,
                    reason="ALREADY_SENT",
                    existing_record=record,
                )

            if record.status == DeliveryStatus.PENDING:
                updated_at = record.updated_at
                if updated_at.tzinfo is None:
                    updated_at = updated_at.replace(tzinfo=timezone.utc)
                if now - updated_at < self._stale_pending_delta:
                    return ClaimResult(
                        acquired=False,
                        delivery_id=delivery_id,
                        reason="IN_PROGRESS",
                        existing_record=record,
                    )

            attempt_count = int(data.get("attempt_count", 1)) + 1
            transaction.set(
                ref,
                {
                    "status": DeliveryStatus.PENDING.value,
                    "attempt_count": attempt_count,
                    "updated_at": now,
                    "error_message": None,
                    "poster_filename": task.event.poster_filename,
                    "event_name": task.event.event_name,
                },
                merge=True,
            )
            return ClaimResult(
                acquired=True,
                delivery_id=delivery_id,
                existing_record=record,
            )

        try:
            transaction = self._client.transaction()
            return _txn_claim(transaction)
        except DeliveryStateError:
            raise
        except GoogleAPICallError as exc:
            raise DeliveryStateError(
                f"Failed to claim delivery {delivery_id} in Firestore: {exc}"
            ) from exc

    def mark_sent(self, task: DeliveryTask, *, gmail_message_id: str | None = None) -> None:
        """Mark a claimed delivery as SENT with completion timestamp."""
        delivery_id, ref = self._doc_ref(task)
        now = self._clock()
        try:
            ref.set(
                {
                    "status": DeliveryStatus.SENT.value,
                    "sent_at": now,
                    "updated_at": now,
                    "error_message": None,
                    "gmail_message_id": gmail_message_id,
                },
                merge=True,
            )
        except GoogleAPICallError as exc:
            raise DeliveryStateError(
                f"Failed to mark delivery {delivery_id} as SENT: {exc}"
            ) from exc

    def mark_failed(self, task: DeliveryTask, *, error_message: str) -> None:
        """Mark a claimed delivery as FAILED so future retries can re-attempt."""
        delivery_id, ref = self._doc_ref(task)
        now = self._clock()
        truncated_error = error_message.strip()[:2000]
        try:
            ref.set(
                {
                    "status": DeliveryStatus.FAILED.value,
                    "updated_at": now,
                    "error_message": truncated_error,
                },
                merge=True,
            )
        except GoogleAPICallError as exc:
            raise DeliveryStateError(
                f"Failed to mark delivery {delivery_id} as FAILED: {exc}"
            ) from exc
