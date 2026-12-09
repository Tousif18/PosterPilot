# PosterPilot Deployment & Operations Guide

This guide walks through setting up **PosterPilot** on Google Cloud so it runs automatically every night at **10:00 PM IST (`Asia/Kolkata`)** without relying on your laptop.

---

## 1. Prerequisites

- A Google Cloud Project with billing enabled.
- [Google Cloud CLI (`gcloud`)](https://cloud.google.com/sdk/docs/install) installed locally or access to **Google Cloud Shell** (recommended on Windows for running the `.sh` scripts).
- Python 3.11+ locally (only needed for the one-time Gmail OAuth token setup).
- Access to the sender Gmail account (`rishitaseal1@gmail.com`).

---

## 2. Provision Google Cloud Infrastructure

Run `scripts/setup_gcp.sh` (in Cloud Shell or Git Bash) after setting your project ID and a globally unique GCS bucket name:

```bash
export GCP_PROJECT_ID="your-gcp-project-id"
export GCS_BUCKET_NAME="your-unique-posterpilot-bucket"
export GCP_REGION="asia-south1"

bash scripts/setup_gcp.sh
```

This script:
1. Enables required APIs (`run`, `cloudscheduler`, `firestore`, `storage`, `secretmanager`, `sheets`, `gmail`, `artifactregistry`, `cloudbuild`).
2. Creates the GCS bucket (`gs://$GCS_BUCKET_NAME`), Firestore Native database, and Artifact Registry repository.
3. Creates two least-privilege service accounts:
   - `posterpilot-runner@<PROJECT_ID>.iam.gserviceaccount.com` (used by Cloud Run Job)
   - `posterpilot-scheduler@<PROJECT_ID>.iam.gserviceaccount.com` (used by Cloud Scheduler)
4. Grants `posterpilot-runner`:
   - `roles/storage.objectViewer` on the poster bucket
   - `roles/datastore.user` on Firestore
   - `roles/logging.logWriter`
   - `roles/secretmanager.secretAccessor` on `posterpilot-gmail-oauth`

---

## 3. Configure Gmail API OAuth2 Secret (One-Time Setup)

Because `rishitaseal1@gmail.com` is a personal `@gmail.com` account (not a Google Workspace domain), unattended execution requires an OAuth2 refresh token stored in Secret Manager:

1. In Google Cloud Console, go to **APIs & Services → OAuth consent screen**:
   - Choose **External** (or Internal if applicable).
   - Add `rishitaseal1@gmail.com` under **Test users** (or publish the app in Production so refresh tokens do not expire after 7 days).
   > **Important:** Apps left in **Testing** mode expire refresh tokens after 7 days. Set Publishing status to **In production** (you do not need verification for personal use—click "Advanced → Go to PosterPilot (unsafe)" during the one-time consent).
2. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Desktop app**
   - Download the JSON file (e.g., `client_secret.json`).
3. Run the local helper script once from your workstation:
   ```powershell
   .venv\Scripts\python.exe scripts\generate_gmail_token.py `
     --client-secrets path\to\client_secret.json `
     --output gmail_oauth_secret.json
   ```
   Sign in as `rishitaseal1@gmail.com` and approve the Gmail send permission.
4. Upload the generated secret to Google Secret Manager, then delete the local files:
   ```bash
   gcloud secrets versions add posterpilot-gmail-oauth \
     --project="$GCP_PROJECT_ID" \
     --data-file="gmail_oauth_secret.json"
   ```
   Delete `gmail_oauth_secret.json` and `client_secret.json` from your laptop after uploading.

---

## 4. Set Up the Google Sheet

Create a Google Spreadsheet with two tabs:

### Tab 1: `Events`
Row 1 must contain these column headers:

| `event_id` | `event_name` | `mm_dd` | `poster_filename` | `recipient_email` | `subject` | `body` | `enabled` |
|---|---|---|---|---|---|---|---|
| `human-rights-day` | `Human Rights Day` | `12-10` | `human_rights_day.png` | `editor@example.com` | | | `TRUE` |

**Column rules:**
- **`mm_dd`**: Format the entire column in Google Sheets as **Format → Number → Plain text** before pasting/typing dates so Sheets does not turn `12-10` into `10-Dec`.
- **`poster_filename`**: Exact file path inside the GCS bucket (or relative to `GCS_POSTER_PREFIX`).
- **`recipient_email`**: Single email or comma-separated list (e.g. `a@example.com, b@example.com`).
- **`subject` / `body`**: Optional overrides. Leave blank to use the default message, or use placeholders `{event_name}`, `{target_date}`, `{mm_dd}`, `{poster_filename}`.
- **`enabled`**: `TRUE` to send, `FALSE` to skip that single event.

### Tab 2: `Settings` (Operator Pause Switch)
Add two rows:

| `Setting` | `Value` |
|---|---|
| `PAUSE_DELIVERY` | `FALSE` |

- To **pause all deliveries** without opening Google Cloud Console, change `FALSE` to `TRUE` (or `YES`).
- To **resume**, change it back to `FALSE` (or `NO`).

### Share the Spreadsheet
Click **Share** on the Google Sheet and grant **Viewer** access to:
`posterpilot-runner@<YOUR_PROJECT_ID>.iam.gserviceaccount.com`

Copy the Spreadsheet ID from its URL (`https://docs.google.com/spreadsheets/d/<GOOGLE_SHEET_ID>/edit`).

---

## 5. Upload Poster Images to Cloud Storage

Upload your ~57 poster files to the GCS bucket:

```bash
gcloud storage cp ./posters/* "gs://${GCS_BUCKET_NAME}/"
```

---

## 6. Build & Deploy the Cloud Run Job

```bash
export GCP_PROJECT_ID="your-gcp-project-id"
export GCS_BUCKET_NAME="your-unique-posterpilot-bucket"
export GOOGLE_SHEET_ID="your-google-spreadsheet-id"
export DRY_RUN="true"

bash scripts/deploy_job.sh
```

Run an immediate test execution in dry-run mode:

```bash
gcloud run jobs execute posterpilot \
  --project="$GCP_PROJECT_ID" \
  --region="$GCP_REGION" \
  --wait
```

Inspect logs in Cloud Console (**Cloud Run → Jobs → posterpilot → Logs**) to confirm:
- Sheet metadata loaded without row errors.
- Tomorrow's IST date is calculated accurately.
- Matching posters are found in GCS.
- No emails are sent while `DRY_RUN=true`.

Once verified, switch to live mode:

```bash
gcloud run jobs update posterpilot \
  --project="$GCP_PROJECT_ID" \
  --region="$GCP_REGION" \
  --update-env-vars="DRY_RUN=false"
```

---

## 7. Schedule Daily 10:00 PM IST Execution

```bash
bash scripts/setup_scheduler.sh
```

This creates a Cloud Scheduler job (`posterpilot-daily-10pm-ist`) configured with:
- **Cron**: `0 22 * * *`
- **Timezone**: `Asia/Kolkata`
- **Target**: Cloud Run Jobs `:run` endpoint authenticated via `posterpilot-scheduler` service account.

---

## 8. Operations & Troubleshooting

- **How to pause/resume (non-technical operator):** Change `PAUSE_DELIVERY` in the Google Sheet `Settings` tab between `TRUE` and `FALSE`.
- **How to re-run a failed night safely:** Fix the missing poster or recipient email, then execute `gcloud run jobs execute posterpilot --region=$GCP_REGION --wait`. Firestore skips any recipients already marked `SENT` and only retries `FAILED` or unsent deliveries.
- **Monitoring:** Create a Cloud Monitoring alert policy on Cloud Run Job executions where `status != 0` or log entries with `severity=ERROR` so you are notified immediately if a poster is missing or an email fails.
