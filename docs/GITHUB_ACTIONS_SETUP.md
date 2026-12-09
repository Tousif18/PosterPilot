# Recommended deployment: GitHub Actions + Google services

This is the simplest deployment path for PosterPilot. GitHub Actions runs the Python script on a schedule; Google Sheets stores the event list, Google Drive stores poster images, Gmail sends them, and Firestore remembers completed deliveries.

No web app, frontend, always-on computer, Cloud Run service, Cloud Scheduler job, Cloud Storage bucket or Secret Manager instance is needed for this deployment.

## Services and responsibilities

| Service | Purpose |
|---|---|
| GitHub Actions | Runs PosterPilot daily and supports manual dry-runs |
| Google Sheets API | Reads event details and the pause switch |
| Google Drive API | Downloads poster files |
| Gmail API | Sends poster attachments |
| Firebase Firestore | Stores delivery state and prevents ordinary duplicate runs |
| GitHub Actions Secrets | Stores credentials |

**Cost note:** this design uses free-tier services, but quotas, account eligibility and product terms can change. GitHub Actions usage for private repositories is subject to the plan's included minutes; public-repository standard runners are generally free. Firestore Spark has usage limits. Check current quotas before relying on this for business-critical delivery. Do not enable billing just to follow this guide.

## 1. Create a Firebase project and Firestore database

1. Open the [Firebase Console](https://console.firebase.google.com/) and create a project.
2. Keep the project on the **Spark (no-cost) plan** if you want to avoid billing.
3. Open **Build → Firestore Database → Create database**.
4. Choose **Firestore Native mode** and select a location. The database location cannot easily be changed later.
5. Note the Firebase / Google Cloud **Project ID**. Use it as the `GCP_PROJECT_ID` GitHub Secret.

In the linked Google Cloud project, enable these APIs:

- Cloud Firestore API — `firestore.googleapis.com`
- Google Sheets API — `sheets.googleapis.com`
- Google Drive API — `drive.googleapis.com`
- Gmail API — `gmail.googleapis.com`

## 2. Create a service account

1. In [Google Cloud Console](https://console.cloud.google.com/), select the same project.
2. Open **IAM & Admin → Service Accounts → Create service account**.
3. Name it `posterpilot-runner`.
4. Grant it the **Cloud Datastore User** role (`roles/datastore.user`) so the application can read and write Firestore delivery records.
5. Create a JSON key for this service account and download it once.
6. Copy the service-account email. Share the Google Sheet and poster Drive folder with this address as **Viewer**.

The service account does not need Editor access to the Sheet or Drive folder. It uses those services only to read data and poster files.

**Credential safety:** never commit the downloaded JSON key to Git. Store its complete contents in the GitHub Actions Secret below. Delete local copies after securely storing the secret. If a key is exposed, revoke it and create a replacement.

Some Google Cloud organizations disable service-account key creation by policy. If that applies, use an approved keyless authentication setup instead of weakening the organization policy.

## 3. Prepare the Google Sheet

Create a spreadsheet with two tabs named exactly `Events` and `Settings`.

### Events tab

Use these headers in row 1:

| event_id | event_name | mm_dd | poster_filename | recipient_email | subject | body | enabled |
|---|---|---|---|---|---|---|---|
| spring-festival | Spring Festival | 01-15 | spring_festival.png | recipient@example.com | | | TRUE |

- `event_id`: stable unique identifier; recommended.
- `event_name`: occasion name.
- `mm_dd`: annual date in `MM-DD` format. Format this column as **Plain text** before entering dates so Sheets does not convert the value.
- `poster_filename`: exact filename in the configured Drive folder.
- `recipient_email`: one address or comma-separated addresses.
- `subject` and `body`: optional templates. Supported placeholders include `{event_name}`, `{target_date}`, `{mm_dd}` and `{poster_filename}`.
- `enabled`: `TRUE` to include the row, `FALSE` to skip it. Blank defaults to enabled.

The date is matched by month and day every year. February 29 is accepted as a valid annual date.

### Settings tab

Add the pause switch:

| Setting | Value |
|---|---|
| PAUSE_DELIVERY | FALSE |

Set the value to `TRUE` to pause all deliveries; set it to `FALSE` to resume.

Copy the spreadsheet ID from its URL (the value between `/d/` and `/edit`).

## 4. Prepare the Google Drive poster folder

1. Create one Drive folder for the posters and upload the images.
2. Ensure every `poster_filename` value in the Sheet exactly matches a file name in this folder.
3. Share the folder with the service-account email as **Viewer**.
4. Copy the folder ID from the Drive folder URL.

If two files in the folder have the same name, rename them so each poster filename is unique.

## 5. Configure Gmail OAuth2

PosterPilot sends email through the Gmail API using an OAuth refresh token. The sender address must be the account that grants this permission.

1. In Google Cloud Console, open **APIs & Services → OAuth consent screen** and configure the app.
2. For a personal Gmail account, choose **External** if required by the account type and add the sender account as a test user while developing.
3. Create an OAuth client ID with application type **Desktop app** and download its client JSON.
4. Run the helper locally:

   ```powershell
   .venv\Scripts\python.exe scripts\generate_gmail_token.py --client-secrets path\to\client_secret.json --output gmail_oauth_secret.json
   ```

5. Sign in as the intended sender and grant the Gmail send permission.
6. Store the complete generated JSON file contents in the GitHub Actions Secret `GMAIL_OAUTH_JSON`. Do not commit either JSON file.

**Important OAuth expiry detail:** external OAuth apps left in **Testing** can have refresh tokens expire after seven days when requesting Gmail scopes. For unattended daily use, review Google's current OAuth publishing and verification requirements and move the app out of Testing if appropriate. Publishing does not automatically mean Google has verified the app; an unverified-app warning or user limits may still apply. Keep the app restricted to intended users and request only the Gmail send scope used by this project.

If Gmail later reports an invalid or expired refresh token, repeat the consent flow and update the GitHub Secret.

## 6. Add GitHub Actions Secrets

In the repository, open **Settings → Secrets and variables → Actions → New repository secret**.

Create these repository secrets:

| Secret name | Value |
|---|---|
| `GCP_PROJECT_ID` | Firebase / Google Cloud Project ID |
| `GOOGLE_SHEET_ID` | Google spreadsheet ID |
| `GDRIVE_FOLDER_ID` | Google Drive poster folder ID |
| `GMAIL_SENDER_EMAIL` | Gmail account that authorized the OAuth token |
| `GCP_SA_KEY_JSON` | Complete service-account key JSON contents |
| `GMAIL_OAUTH_JSON` | Complete Gmail OAuth token JSON contents |

The workflow defaults to Google Drive storage and the `Events!A:H` and `Settings!A:B` ranges. Optional repository variables:

- `POSTER_STORAGE_BACKEND` — leave unset or set to `gdrive`.
- `EVENTS_SHEET_RANGE` — defaults to `Events!A:H`.
- `SETTINGS_SHEET_RANGE` — defaults to `Settings!A:B`.
- `FIRESTORE_COLLECTION` — defaults to `poster_deliveries`.

Do not add credentials as ordinary repository variables. Use **Secrets**.

## 7. Run a dry-run before real delivery

1. Open the repository's **Actions** tab.
2. Select **PosterPilot Daily Delivery**.
3. Click **Run workflow** and set `dry_run` to `true`.
4. Inspect the run logs.

A successful dry-run should confirm that the service account can access Firestore, Sheets and Drive; Sheet rows parse correctly; and tomorrow's matching poster files can be downloaded. Dry-run does not send email or modify delivery records, but it still needs valid credentials and read access.

Then send one controlled live test: temporarily use a test event date that matches tomorrow and a recipient mailbox you control. Set `dry_run=false`, run manually, and verify the received email and attachment. Remove the temporary test row afterwards.

Only after this test succeeds should you rely on the scheduled workflow.

## 8. Daily schedule and operating notes

The workflow uses:

```yaml
schedule:
  - cron: "30 16 * * *"
```

That is **16:30 UTC = 22:00 (10:00 PM) IST**. The application independently uses `Asia/Kolkata` to calculate tomorrow's date.

GitHub Actions scheduled workflows are best-effort, not an exact-time service. GitHub may delay scheduled runs during high load. In public repositories, scheduled workflows may be automatically disabled after 60 days without repository activity. Check the Actions tab periodically.

For a scheduled run to work, the workflow must exist on the repository's default branch and Actions must be enabled.

## 9. Troubleshooting

- **Missing secret:** check the exact secret names in Step 6.
- **Permission denied for Sheets or Drive:** share the spreadsheet and folder with the service-account email.
- **Firestore permission error:** confirm the Firestore API is enabled and the service account has `roles/datastore.user`.
- **Gmail invalid_grant / refresh error:** check OAuth app publishing status and regenerate the refresh token if it has expired or been revoked.
- **Poster not found:** compare the Sheet filename with the exact Drive filename; check for duplicate filenames.
- **No matching event:** confirm `mm_dd` is plain text in `MM-DD` format and `enabled` is not `FALSE`.
- **Pause:** inspect `PAUSE_DELIVERY` in the Sheet's `Settings` tab.

## Delivery reliability caveat

Firestore prevents normal repeat runs from sending an event-recipient delivery already marked `SENT`. Gmail and Firestore cannot commit atomically. A network interruption after Gmail accepts a message can leave the result uncertain. Before retrying an uncertain delivery, inspect the sender's Sent folder and the corresponding Firestore record. Do not assume exactly-once email delivery.
