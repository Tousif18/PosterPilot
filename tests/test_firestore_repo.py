"""Unit tests for FirestoreDeliveryRepository and duplicate prevention."""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest
from google.api_core.exceptions import ServiceUnavailable

from posterpilot.clients.firestore_repo import (
    FirestoreDeliveryRepository,
    build_delivery_id,
)
from posterpilot.exceptions import DeliveryStateError
from posterpilot.models import DeliveryStatus, DeliveryTask, EventRecord


class _FakeSnapshot:
    def __init__(self, doc_id: str, data: dict[str, Any] | None) -> None:
        self.id = doc_id
        self._data = deepcopy(data)

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict[str, Any] | None:
        return deepcopy(self._data)


class _FakeDocumentRef:
    def __init__(self, store: dict[str, dict[str, Any]], doc_id: str) -> None:
        self._store = store
        self.id = doc_id

    def get(self, transaction: Any | None = None) -> _FakeSnapshot:
        _ = transaction
        return _FakeSnapshot(self.id, self._store.get(self.id))

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        if merge and self.id in self._store:
            self._store[self.id].update(deepcopy(data))
        else:
            self._store[self.id] = deepcopy(data)


class _FakeCollectionRef:
    def __init__(self, store: dict[str, dict[str, Any]]) -> None:
        self._store = store

    def document(self, doc_id: str) -> _FakeDocumentRef:
        return _FakeDocumentRef(self._store, doc_id)


class _FakeTransaction:
    """Minimal transaction mock compatible with @firestore.transactional."""

    def __init__(self) -> None:
        self._read_only = False
        self._max_attempts = 1
        self._id = b"fake-txn"

    def _begin(self, retry_id: bytes | None = None) -> None:
        _ = retry_id

    def _commit(self) -> list[Any]:
        return []

    def _rollback(self) -> None:
        pass

    def _clean_up(self) -> None:
        pass

    def set(self, ref: _FakeDocumentRef, data: dict[str, Any], merge: bool = False) -> None:
        ref.set(data, merge=merge)


class _FakeFirestoreClient:
    def __init__(self) -> None:
        self.collections: dict[str, dict[str, dict[str, Any]]] = {}

    def collection(self, name: str) -> _FakeCollectionRef:
        store = self.collections.setdefault(name, {})
        return _FakeCollectionRef(store)

    def transaction(self) -> _FakeTransaction:
        return _FakeTransaction()


def _sample_task(
    event_id: str = "diwali",
    recipient: str = "editor@example.com",
    target_date: date = date(2026, 11, 8),
) -> DeliveryTask:
    event = EventRecord(
        event_id=event_id,
        event_name="Diwali",
        mm_dd="11-08",
        poster_filename="diwali.png",
        recipients=(recipient,),
    )
    return DeliveryTask(event=event, recipient_email=recipient, target_date=target_date)


def test_build_delivery_id_is_deterministic_and_recipient_case_insensitive() -> None:
    id_a = build_delivery_id("2026-11-08", "Diwali/2026", "User@Example.COM")
    id_b = build_delivery_id("2026-11-08", "Diwali/2026", "user@example.com")
    id_other = build_delivery_id("2026-11-08", "Diwali/2026", "other@example.com")

    assert id_a == id_b
    assert id_a != id_other
    assert id_a.startswith("2026-11-08__diwali-2026__")
    assert "/" not in id_a


def test_claim_and_mark_sent_prevents_duplicate_delivery() -> None:
    now = datetime(2026, 11, 7, 16, 30, tzinfo=timezone.utc)
    client = _FakeFirestoreClient()
    repo = FirestoreDeliveryRepository(
        project_id="test-proj",
        collection_name="poster_deliveries",
        client=client,
        clock=lambda: now,
    )
    task = _sample_task()

    assert repo.has_been_sent(task) is False

    first_claim = repo.claim_delivery(task)
    assert first_claim.acquired is True

    repo.mark_sent(task, gmail_message_id="msg-123")
    assert repo.has_been_sent(task) is True

    second_claim = repo.claim_delivery(task)
    assert second_claim.acquired is False
    assert second_claim.reason == "ALREADY_SENT"
    assert second_claim.existing_record is not None
    assert second_claim.existing_record.status == DeliveryStatus.SENT
    assert second_claim.existing_record.gmail_message_id == "msg-123"


def test_different_recipients_for_same_event_do_not_collide() -> None:
    client = _FakeFirestoreClient()
    repo = FirestoreDeliveryRepository(project_id="test-proj", client=client)

    task_1 = _sample_task(recipient="alice@example.com")
    task_2 = _sample_task(recipient="bob@example.com")

    assert repo.claim_delivery(task_1).acquired is True
    repo.mark_sent(task_1, gmail_message_id="msg-1")

    assert repo.has_been_sent(task_1) is True
    assert repo.has_been_sent(task_2) is False
    assert repo.claim_delivery(task_2).acquired is True


def test_failed_delivery_can_be_retried_and_increments_attempt_count() -> None:
    current_time = datetime(2026, 11, 7, 16, 30, tzinfo=timezone.utc)
    client = _FakeFirestoreClient()
    repo = FirestoreDeliveryRepository(
        project_id="test-proj",
        client=client,
        clock=lambda: current_time,
    )
    task = _sample_task()

    first_claim = repo.claim_delivery(task)
    assert first_claim.acquired is True
    repo.mark_failed(task, error_message="Transient Gmail 503 error")

    current_time = current_time + timedelta(minutes=2)
    retry_claim = repo.claim_delivery(task)
    assert retry_claim.acquired is True
    assert retry_claim.existing_record is not None
    assert retry_claim.existing_record.status == DeliveryStatus.FAILED

    stored = client.collections["poster_deliveries"][retry_claim.delivery_id]
    assert stored["attempt_count"] == 2
    assert stored["error_message"] is None


def test_active_pending_blocks_concurrent_run_until_stale() -> None:
    current_time = datetime(2026, 11, 7, 16, 30, tzinfo=timezone.utc)
    client = _FakeFirestoreClient()
    repo = FirestoreDeliveryRepository(
        project_id="test-proj",
        client=client,
        stale_pending_seconds=900,
        clock=lambda: current_time,
    )
    task = _sample_task()

    assert repo.claim_delivery(task).acquired is True

    # 2 minutes later: still actively PENDING -> blocked
    current_time = current_time + timedelta(minutes=2)
    blocked = repo.claim_delivery(task)
    assert blocked.acquired is False
    assert blocked.reason == "IN_PROGRESS"

    # 16 minutes later: stale PENDING -> reclaimed
    current_time = current_time + timedelta(minutes=14)
    reclaimed = repo.claim_delivery(task)
    assert reclaimed.acquired is True


def test_firestore_api_errors_raise_delivery_state_error() -> None:
    class _BrokenDocRef:
        def get(self, transaction: Any | None = None) -> Any:
            _ = transaction
            raise ServiceUnavailable("Firestore unavailable")

        def set(self, data: dict[str, Any], merge: bool = False) -> None:
            _ = (data, merge)
            raise ServiceUnavailable("Firestore unavailable")

    class _BrokenCollection:
        def document(self, doc_id: str) -> _BrokenDocRef:
            _ = doc_id
            return _BrokenDocRef()

    class _BrokenClient:
        def collection(self, name: str) -> _BrokenCollection:
            _ = name
            return _BrokenCollection()

        def transaction(self) -> _FakeTransaction:
            return _FakeTransaction()

    repo = FirestoreDeliveryRepository(project_id="test-proj", client=_BrokenClient())
    task = _sample_task()

    with pytest.raises(DeliveryStateError):
        repo.has_been_sent(task)
    with pytest.raises(DeliveryStateError):
        repo.claim_delivery(task)
    with pytest.raises(DeliveryStateError):
        repo.mark_sent(task)
    with pytest.raises(DeliveryStateError):
        repo.mark_failed(task, error_message="err")
