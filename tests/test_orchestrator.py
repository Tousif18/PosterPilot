"""End-to-end orchestrator unit tests covering pause, dry-run, idempotency, and error isolation."""

from __future__ import annotations

from datetime import date, datetime, timezone

from posterpilot.clients.firestore_repo import ClaimResult
from posterpilot.clients.sheets_client import SheetEventsResult
from posterpilot.clients.storage_client import PosterAsset
from posterpilot.config import Settings
from posterpilot.exceptions import EmailSendError, PosterNotFoundError
from posterpilot.models import DeliveryTask, EventRecord
from posterpilot.orchestrator import PosterPilotOrchestrator


class _FakeSheetsReader:
    def __init__(self, *, paused: bool = False, result: SheetEventsResult | None = None) -> None:
        self._paused = paused
        self._result = result or SheetEventsResult()
        self.load_called = False

    def is_delivery_paused(self) -> bool:
        return self._paused

    def load_events(self) -> SheetEventsResult:
        self.load_called = True
        return self._result


class _FakeStorageReader:
    def __init__(self, assets: dict[str, PosterAsset | Exception]) -> None:
        self._assets = assets
        self.fetch_counts: dict[str, int] = {}

    def fetch_poster(self, poster_filename: str) -> PosterAsset:
        self.fetch_counts[poster_filename] = self.fetch_counts.get(poster_filename, 0) + 1
        item = self._assets[poster_filename]
        if isinstance(item, Exception):
            raise item
        return item


class _FakeDeliveryRepo:
    def __init__(self, *, already_sent_keys: set[tuple[str, str]] | None = None) -> None:
        self.sent_keys: set[tuple[str, str]] = set(already_sent_keys or set())
        self.failed_keys: dict[tuple[str, str], str] = {}
        self.claim_calls = 0
        self.mark_sent_calls = 0
        self.mark_failed_calls = 0

    def _key(self, task: DeliveryTask) -> tuple[str, str]:
        return (task.event.event_id, task.recipient_email)

    def has_been_sent(self, task: DeliveryTask) -> bool:
        return self._key(task) in self.sent_keys

    def claim_delivery(self, task: DeliveryTask) -> ClaimResult:
        self.claim_calls += 1
        key = self._key(task)
        delivery_id = f"{task.target_date.isoformat()}__{task.event.event_id}__{task.recipient_email}"
        if key in self.sent_keys:
            return ClaimResult(acquired=False, delivery_id=delivery_id, reason="ALREADY_SENT")
        return ClaimResult(acquired=True, delivery_id=delivery_id)

    def mark_sent(self, task: DeliveryTask, *, gmail_message_id: str | None = None) -> None:
        _ = gmail_message_id
        self.mark_sent_calls += 1
        self.sent_keys.add(self._key(task))

    def mark_failed(self, task: DeliveryTask, *, error_message: str) -> None:
        self.mark_failed_calls += 1
        self.failed_keys[self._key(task)] = error_message


class _FakeEmailSender:
    def __init__(self, *, failing_recipients: set[str] | None = None) -> None:
        self._failing_recipients = failing_recipients or set()
        self.sent_messages: list[tuple[str, str, str]] = []

    def send_poster_email(
        self,
        *,
        event: EventRecord,
        recipient_email: str,
        target_date: date,
        poster: PosterAsset,
    ) -> str:
        _ = target_date
        if recipient_email in self._failing_recipients:
            raise EmailSendError(f"SMTP/Gmail failure for {recipient_email}")
        self.sent_messages.append((event.event_id, recipient_email, poster.filename))
        return f"msg-{len(self.sent_messages)}"


def _base_settings(*, dry_run: bool = False, delivery_paused: bool = False) -> Settings:
    return Settings.from_env(
        {
            "GCP_PROJECT_ID": "proj-1",
            "GCS_BUCKET_NAME": "bucket-1",
            "GOOGLE_SHEET_ID": "sheet-1",
            "GMAIL_SENDER_EMAIL": "rishitaseal1@gmail.com",
            "GMAIL_SECRET_ID": "posterpilot-gmail-oauth",
            "TIMEZONE": "Asia/Kolkata",
            "DRY_RUN": "true" if dry_run else "false",
            "DELIVERY_PAUSED": "true" if delivery_paused else "false",
        }
    )


# 2026-12-09 22:00 IST == 2026-12-09 16:30 UTC -> tomorrow is 2026-12-10
_FIXED_NOW_UTC = datetime(2026, 12, 9, 16, 30, tzinfo=timezone.utc)


def test_orchestrator_stops_early_when_env_paused() -> None:
    sheets = _FakeSheetsReader(paused=False)
    repo = _FakeDeliveryRepo()
    sender = _FakeEmailSender()

    orchestrator = PosterPilotOrchestrator(
        settings=_base_settings(delivery_paused=True),
        sheets_reader=sheets,
        storage_reader=_FakeStorageReader({}),
        delivery_repo=repo,
        email_sender=sender,
    )
    summary = orchestrator.run(now=_FIXED_NOW_UTC)

    assert summary.paused is True
    assert sheets.load_called is False
    assert sender.sent_messages == []


def test_orchestrator_stops_early_when_sheet_paused() -> None:
    sheets = _FakeSheetsReader(paused=True)
    orchestrator = PosterPilotOrchestrator(
        settings=_base_settings(),
        sheets_reader=sheets,
        storage_reader=_FakeStorageReader({}),
        delivery_repo=_FakeDeliveryRepo(),
        email_sender=_FakeEmailSender(),
    )
    summary = orchestrator.run(now=_FIXED_NOW_UTC)

    assert summary.paused is True
    assert "Google Sheet" in (summary.pause_reason or "")
    assert sheets.load_called is False


def test_orchestrator_delivers_matching_events_and_caches_poster_per_event() -> None:
    events = [
        EventRecord(
            event_id="human-rights-day",
            event_name="Human Rights Day",
            mm_dd="12-10",
            poster_filename="hrd.png",
            recipients=("alice@example.com", "bob@example.com"),
        ),
        EventRecord(
            event_id="later-event",
            event_name="Later Event",
            mm_dd="12-15",
            poster_filename="later.png",
            recipients=("alice@example.com",),
        ),
    ]
    storage = _FakeStorageReader(
        {
            "hrd.png": PosterAsset(
                object_name="hrd.png",
                filename="hrd.png",
                content=b"png-bytes",
                content_type="image/png",
            )
        }
    )
    repo = _FakeDeliveryRepo()
    sender = _FakeEmailSender()

    orchestrator = PosterPilotOrchestrator(
        settings=_base_settings(),
        sheets_reader=_FakeSheetsReader(result=SheetEventsResult(events=events)),
        storage_reader=storage,
        delivery_repo=repo,
        email_sender=sender,
    )
    summary = orchestrator.run(now=_FIXED_NOW_UTC)

    assert summary.target_date == date(2026, 12, 10)
    assert summary.matched_events == 1
    assert summary.total_deliveries == 2
    assert summary.sent_count == 2
    assert summary.failed_count == 0
    assert storage.fetch_counts["hrd.png"] == 1
    assert sender.sent_messages == [
        ("human-rights-day", "alice@example.com", "hrd.png"),
        ("human-rights-day", "bob@example.com", "hrd.png"),
    ]


def test_orchestrator_skips_duplicates_and_isolates_missing_poster_or_send_errors() -> None:
    events = [
        EventRecord(
            event_id="already-done",
            event_name="Already Done",
            mm_dd="12-10",
            poster_filename="done.png",
            recipients=("alice@example.com",),
        ),
        EventRecord(
            event_id="missing-poster",
            event_name="Missing Poster",
            mm_dd="12-10",
            poster_filename="missing.png",
            recipients=("alice@example.com",),
        ),
        EventRecord(
            event_id="partial-send",
            event_name="Partial Send",
            mm_dd="12-10",
            poster_filename="ok.png",
            recipients=("bad@example.com", "good@example.com"),
        ),
    ]
    storage = _FakeStorageReader(
        {
            "missing.png": PosterNotFoundError("not in bucket"),
            "ok.png": PosterAsset(
                object_name="ok.png",
                filename="ok.png",
                content=b"ok-bytes",
                content_type="image/png",
            ),
        }
    )
    repo = _FakeDeliveryRepo(already_sent_keys={("already-done", "alice@example.com")})
    sender = _FakeEmailSender(failing_recipients={"bad@example.com"})

    orchestrator = PosterPilotOrchestrator(
        settings=_base_settings(),
        sheets_reader=_FakeSheetsReader(
            result=SheetEventsResult(events=events, row_errors=["Sheet row 9: invalid date"])
        ),
        storage_reader=storage,
        delivery_repo=repo,
        email_sender=sender,
    )
    summary = orchestrator.run(now=_FIXED_NOW_UTC)

    assert summary.skipped_duplicate_count == 1
    assert summary.sent_count == 1
    # 1 sheet row error + 1 missing poster + 1 gmail failure = 3
    assert summary.failed_count == 3
    assert summary.has_failures is True
    assert ("missing-poster", "alice@example.com") in repo.failed_keys
    assert ("partial-send", "bad@example.com") in repo.failed_keys
    assert ("partial-send", "good@example.com") in repo.sent_keys


def test_dry_run_never_sends_emails_or_mutates_firestore() -> None:
    events = [
        EventRecord(
            event_id="human-rights-day",
            event_name="Human Rights Day",
            mm_dd="12-10",
            poster_filename="hrd.png",
            recipients=("alice@example.com", "bob@example.com"),
        )
    ]
    storage = _FakeStorageReader(
        {
            "hrd.png": PosterAsset(
                object_name="hrd.png",
                filename="hrd.png",
                content=b"png-bytes",
                content_type="image/png",
            )
        }
    )
    repo = _FakeDeliveryRepo(already_sent_keys={("human-rights-day", "alice@example.com")})
    sender = _FakeEmailSender()

    orchestrator = PosterPilotOrchestrator(
        settings=_base_settings(dry_run=True),
        sheets_reader=_FakeSheetsReader(result=SheetEventsResult(events=events)),
        storage_reader=storage,
        delivery_repo=repo,
        email_sender=sender,
    )
    summary = orchestrator.run(now=_FIXED_NOW_UTC)

    assert summary.dry_run is True
    assert summary.skipped_duplicate_count == 1
    assert summary.dry_run_count == 1
    assert summary.sent_count == 0
    assert summary.failed_count == 0
    assert repo.claim_calls == 0
    assert repo.mark_sent_calls == 0
    assert repo.mark_failed_calls == 0
    assert sender.sent_messages == []
