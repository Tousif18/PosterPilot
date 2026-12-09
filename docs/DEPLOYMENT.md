# Optional deployment: Google Cloud Run Jobs + Cloud Scheduler

> **This is an alternative deployment, not the recommended setup.** For the simple PosterPilot use case, use [GitHub Actions + Google Drive](GITHUB_ACTIONS_SETUP.md) instead. The Cloud Run route provisions additional infrastructure and requires a Google Cloud project with billing enabled.

This guide is retained for users who deliberately want Google Cloud to run PosterPilot instead of GitHub Actions.

## 1. Prerequisites

- A Google Cloud project with billing enabled.
- Google Cloud CLI (`gcloud`) installed locally or access to Cloud Shell.
- Python 3.11+ for the one-time Gmail OAuth token setup.
- Access to the Gmail account that will send the posters.

## 2. Provision Google Cloud infrastructure

Set your project and a globally unique Cloud Storage bucket name:

```bash
export GCP_PROJECT_ID="your-gcp-project-id"
export GCS_BUCKET_NAME="your-unique-posterpilot-bucket"
export GCP_REGION="asia-south1"
bash scripts/setup_gcp.sh
```

The script enables required APIs and creates the Cloud Storage bucket, Firestore database, Artifact Registry repository, service accounts and Secret Manager secret.

## 3. Configure Gmail OAuth2

1. Configure the OAuth consent screen in Google Cloud Console.
2. Create an OAuth client ID with application type **Desktop app**.
3. Run the helper locally:

   ```powershell
   .venv\Scripts\python.exe scripts\generate_gmail_token.py --client-secrets path\to\client_secret.json --output gmail_oauth_secret.json
   ```

4. Sign in as the intended sender account and grant Gmail send permission.
5. Upload the generated token JSON to Secret Manager:

   ```bash
   gcloud secrets versions add posterpilot-gmail-oauth --project="$GCP_PROJECT_ID" --data-file="gmail_oauth_secret.json"
   ```

6. Delete local OAuth JSON files after securely storing the token.

External OAuth apps left in Testing mode can have refresh tokens expire after seven days for Gmail scopes. Review Google's current publishing and verification requirements before unattended use.

## 4. Configure the Google Sheet

Create two tabs: `Events` and `Settings`.

The `Events` tab must have these headers in row 1:

| event_id | event_name | mm_dd | poster_filename | recipient_email | subject | body | enabled |
|---|---|---|---|---|---|---|---|
| spring-festival | Spring Festival | 01-15 | spring_festival.png | recipient@example.com | | | TRUE |

Format `mm_dd` as Plain text before entering annual dates. Poster filenames must match objects in the configured Cloud Storage bucket. Recipient cells can contain one email or comma-separated addresses. Optional subject/body templates support `{event_name}`, `{target_date}`, `{mm_dd}` and `{poster_filename}`.

In the `Settings` tab, add:

| Setting | Value |
|---|---|
| PAUSE_DELIVERY | FALSE |

Share the spreadsheet with the Cloud Run runner service account as Viewer and set `GOOGLE_SHEET_ID` to the spreadsheet ID.

## 5. Upload poster images to Cloud Storage

```bash
gcloud storage cp ./posters/* "gs://${GCS_BUCKET_NAME}/"
```

## 6. Build and deploy the Cloud Run Job

```bash
export GCP_PROJECT_ID="your-gcp-project-id"
export GCS_BUCKET_NAME="your-unique-posterpilot-bucket"
export GOOGLE_SHEET_ID="your-google-spreadsheet-id"
export GMAIL_SENDER_EMAIL="sender@example.com"
export DRY_RUN="true"
bash scripts/deploy_job.sh
```

Run a dry-run execution and inspect Cloud Run logs before enabling live delivery:

```bash
gcloud run jobs execute posterpilot --project="$GCP_PROJECT_ID" --region="$GCP_REGION" --wait
```

After validating the output, switch `DRY_RUN=false` on the Cloud Run Job.

## 7. Schedule daily execution

```bash
bash scripts/setup_scheduler.sh
```

The script configures Cloud Scheduler for `0 22 * * *` in the `Asia/Kolkata` timezone.

## 8. Operations

- Pause or resume by changing `PAUSE_DELIVERY` in the Sheet's `Settings` tab.
- Inspect Cloud Run Job execution logs after failures.
- Before retrying an uncertain delivery, inspect the sender's Sent folder and Firestore record. Gmail and Firestore do not share an atomic transaction, so exactly-once email delivery cannot be guaranteed.
