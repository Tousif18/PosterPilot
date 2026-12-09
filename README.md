# PosterPilot

Automated daily poster delivery system running on Google Cloud Run Jobs and Cloud Scheduler. Every day at **10:00 PM IST (`Asia/Kolkata`)**, PosterPilot checks which recurring annual events (`MM-DD`) occur tomorrow, retrieves their corresponding poster images from Google Cloud Storage, and emails each poster as an attachment via the Gmail API (`rishitaseal1@gmail.com`) with Firestore-backed duplicate prevention.

## Architecture Overview

- **Cloud Scheduler** (`0 22 * * *`, `Asia/Kolkata`) triggers a **Cloud Run Job** (`posterpilot`).
- **Google Sheets API** supplies event metadata (`Events` tab) and an operator-friendly pause switch (`Settings` tab).
- **Google Cloud Storage** stores the poster image files.
- **Firestore** tracks per-`(target_date, event_id, recipient_email)` delivery state (`PENDING` → `SENT` / `FAILED`) to guarantee idempotency and prevent duplicate deliveries.
- **Google Secret Manager** stores Gmail OAuth2 credentials (`client_id`, `client_secret`, `refresh_token`) for unattended execution.
- **Gmail API** sends the poster as an email attachment to the assigned recipient(s) for manual publishing.

## Project Layout

```text
PosterPilot/
├── src/posterpilot/
│   ├── main.py                  # Cloud Run Job / CLI entrypoint
│   ├── config.py                # Environment configuration & validation
│   ├── date_matcher.py          # Asia/Kolkata tomorrow date & MM-DD matching
│   ├── orchestrator.py          # Workflow orchestration, pause & dry-run logic
│   ├── models.py                # Domain dataclasses & enums
│   ├── exceptions.py            # Custom domain exceptions
│   ├── logging_config.py        # Cloud Logging JSON & local console formatters
│   └── clients/
│       ├── sheets_client.py     # Google Sheets Events & Settings reader
│       ├── storage_client.py    # Cloud Storage poster downloader
│       ├── firestore_repo.py    # Firestore atomic claim & delivery history
│       ├── secrets_client.py    # Secret Manager OAuth credential fetcher
│       └── gmail_client.py      # Gmail API MIME attachment sender
├── tests/                       # Unit test suite (52 tests)
├── scripts/
│   ├── generate_gmail_token.py  # One-time OAuth2 refresh token helper
│   ├── setup_gcp.sh             # Provision APIs, GCS, Firestore, SAs, Secret Manager
│   ├── deploy_job.sh            # Build image & deploy Cloud Run Job
│   └── setup_scheduler.sh       # Configure 10:00 PM IST Cloud Scheduler trigger
├── docs/
│   └── DEPLOYMENT.md            # Full GCP setup & operator guide
├── Dockerfile
├── requirements.txt
└── .env.example
```

## Local Setup & Testing

```powershell
# 1. Create virtual environment and install dependencies
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 2. Run unit tests
.venv\Scripts\python.exe -m pytest

# 3. Run a local dry-run (requires .env / ADC credentials)
$env:PYTHONPATH = "src"
.venv\Scripts\python.exe -m posterpilot.main --dry-run
```

## Pause & Dry-Run Controls

- **Non-technical operator pause**: Set `PAUSE_DELIVERY` to `TRUE` (or `YES`) in the Google Sheet `Settings` tab.
- **Ops emergency pause**: Set `DELIVERY_PAUSED=true` on the Cloud Run Job environment variables.
- **Dry-run mode**: Pass `--dry-run` or set `DRY_RUN=true`. Dry-run validates the Sheet and checks poster existence in GCS without sending emails or modifying Firestore.

## Deployment Guides

- **Free Zero-Credit-Card Deployment (GitHub Actions + Firebase Spark + Google Drive):** See [docs/GITHUB_ACTIONS_SETUP.md](docs/GITHUB_ACTIONS_SETUP.md) and [.github/workflows/posterpilot.yml](.github/workflows/posterpilot.yml).
- **Google Cloud Run Jobs + Cloud Scheduler Deployment:** See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
