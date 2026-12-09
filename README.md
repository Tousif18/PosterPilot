# PosterPilot

PosterPilot is a small Python automation that emails the correct occasion poster to its assigned recipient **on the previous day of the occasion**.

The recommended deployment is **GitHub Actions + Google Sheets + Google Drive + Gmail API + Firebase Firestore**. It does not need a frontend, web server, LLM, Cloud Run service, or an always-on computer.

## How it works

1. GitHub Actions starts the Python job every day at **10:00 PM IST**.
2. PosterPilot calculates tomorrow's date in `Asia/Kolkata`.
3. It reads enabled event rows from the `Events` tab in Google Sheets.
4. It finds rows whose annual `MM-DD` date matches tomorrow.
5. It downloads the named poster from a Google Drive folder.
6. It emails the poster as an attachment using the configured Gmail account.
7. Firestore records each delivery so a completed delivery is not intentionally sent again.

Google Sheets also contains a `Settings` tab with a `PAUSE_DELIVERY` switch.

> GitHub scheduled workflows are not guaranteed to start at the exact minute. GitHub may delay scheduled runs during high load.

## Recommended architecture

- **GitHub Actions:** daily scheduled runner and manual dry-run trigger.
- **Google Sheets:** occasion dates, filenames, recipients, email templates and pause switch.
- **Google Drive:** poster image files.
- **Gmail API:** sends the email attachment.
- **Firebase Firestore:** delivery history and duplicate-prevention state.
- **GitHub Actions Secrets:** stores credentials securely.

The scheduled workflow is [.github/workflows/posterpilot.yml](.github/workflows/posterpilot.yml).

## Project layout

```text
PosterPilot/
├── .github/workflows/
│   ├── posterpilot.yml          # Daily 10 PM IST delivery
│   └── tests.yml                # Unit tests on pushes and pull requests
├── src/posterpilot/             # Python application
├── tests/                       # Unit tests
├── scripts/
│   └── generate_gmail_token.py  # One-time Gmail OAuth helper
├── docs/
│   ├── GITHUB_ACTIONS_SETUP.md  # Recommended setup guide
│   └── DEPLOYMENT.md            # Optional Cloud Run alternative
├── requirements.txt
└── requirements-dev.txt
```

## Setup

Follow **[docs/GITHUB_ACTIONS_SETUP.md](docs/GITHUB_ACTIONS_SETUP.md)**. It explains how to configure the Google project, Firestore, service account, Sheet, Drive folder, Gmail OAuth and GitHub Secrets.

Never commit `.env`, OAuth token JSON files, service-account keys or other credentials. Use GitHub Actions Secrets.

## Local development and tests

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest
```

A local dry-run also needs valid Google credentials and the same resource configuration as the deployed job:

```powershell
$env:PYTHONPATH = "src"
$env:DRY_RUN = "true"
python -m posterpilot.main --dry-run
```

The `--dry-run` option validates matching events and poster availability without sending email or writing delivery records. It still needs read access to the configured Google services.

## Operating controls

- **Pause all deliveries:** set `PAUSE_DELIVERY` to `TRUE` in the Google Sheet `Settings` tab.
- **Resume:** set it back to `FALSE`.
- **Manual validation:** open GitHub → Actions → PosterPilot Daily Delivery → Run workflow and select `dry_run=true`.
- **Live manual run:** only select `dry_run=false` after credentials and a test email have been verified.

## Delivery reliability caveat

Firestore prevents ordinary repeat runs from resending a delivery already recorded as `SENT`. However, Gmail and Firestore do not share a transaction. If Gmail accepts an email but the process loses the response or fails before Firestore records `SENT`, the final delivery state can be uncertain. Review the sender's Sent folder and Firestore record before manually retrying an uncertain delivery. This workflow does not guarantee exactly-once email delivery.

## Optional alternative: Google Cloud Run

The repository retains scripts and a separate guide for Cloud Run Jobs + Cloud Scheduler + Cloud Storage. That route requires additional Google Cloud infrastructure and may require billing. It is **not needed for the recommended GitHub Actions setup**. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) only if you deliberately choose that alternative.
