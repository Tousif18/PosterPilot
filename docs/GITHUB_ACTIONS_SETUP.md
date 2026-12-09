# PosterPilot Free Deployment Guide (GitHub Actions + Firebase Spark + Google Drive)

This setup runs **100% free (\$0.00)** with **no credit card or GCP Billing Account required**.

| Component | Service | Cost |
|---|---|---|
| Daily 10:00 PM IST runner | GitHub Actions (`30 16 * * *` UTC) | \$0.00 (2,000 min/mo free) |
| Delivery history & duplicate lock | Firebase Spark Plan (Firestore Native) | \$0.00 (no card required) |
| Event metadata & operator pause switch | Google Sheets API (`1QugMLHwgkJO2o2SWw9ax1Glx9TQG9ZIxNBtZRly5YXY`) | \$0.00 |
| Poster storage (57 PNGs) | Google Drive (`1xr4UjyUl0_SZkf54f7tOUK0cdOK0CxA_`) | \$0.00 |
| Email delivery | Gmail API (`rishitaseal1@gmail.com`) | \$0.00 |

---

## Step 1: Create a Free Firebase / GCP Project (No Billing Needed)

1. Go to [Firebase Console](https://console.firebase.google.com/) and click **Create a project** (name it e.g. `posterpilot-free`). You can disable Google Analytics. Stay on the **Spark (No-cost)** plan — no credit card is asked.
2. In the left menu, click **Build → Firestore Database → Create database**:
   - Choose **Standard edition**, select your location (e.g., `asia-south1` or `nam5`), and start in **Production mode**.
3. Open [Google Cloud Console](https://console.cloud.google.com/) and select that same project (`posterpilot-free`).
4. Enable these 3 free APIs (none of them require billing):
   - **Google Sheets API** (`sheets.googleapis.com`)
   - **Google Drive API** (`drive.googleapis.com`)
   - **Gmail API** (`gmail.googleapis.com`)

---

## Step 2: Create a Service Account & Share Your Sheet + Drive Folder

1. In Google Cloud Console → **IAM & Admin → Service Accounts → Create service account**:
   - Name: `posterpilot-runner`
   - Grant role: **Cloud Datastore User** (`roles/datastore.user`) so it can read/write Firestore.
2. Open the new `posterpilot-runner` service account → **Keys → Add Key → Create new key → JSON**.
   - Download the JSON key file (keep it safe; you will paste its contents into GitHub Secrets as `GCP_SA_KEY_JSON`).
3. Copy the service account email (`posterpilot-runner@<PROJECT_ID>.iam.gserviceaccount.com`) and share **both** of these with it (**Viewer** access):
   - **Google Sheet:** https://docs.google.com/spreadsheets/d/1QugMLHwgkJO2o2SWw9ax1Glx9TQG9ZIxNBtZRly5YXY/edit
   - **Google Drive Posters Folder:** https://drive.google.com/drive/folders/1xr4UjyUl0_SZkf54f7tOUK0cdOK0CxA_

---

## Step 3: Generate Gmail OAuth2 Credentials (`rishitaseal1@gmail.com`)

1. In Google Cloud Console → **APIs & Services → OAuth consent screen**:
   - Choose **External**, fill in App name (`PosterPilot`) and support email, and set Publishing Status to **In production** (so the refresh token does not expire every 7 days).
2. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Desktop app**
   - Download `client_secret.json`.
3. Run the local helper once on your PC:
   ```powershell
   .venv\Scripts\python.exe scripts\generate_gmail_token.py `
     --client-secrets path\to\client_secret.json `
     --output gmail_oauth_secret.json
   ```
   Sign in as **`rishitaseal1@gmail.com`** and grant permission. Keep the JSON contents of `gmail_oauth_secret.json` ready for GitHub Secrets (`GMAIL_OAUTH_JSON`), then delete the local files.

---

## Step 4: Push Repo & Add GitHub Secrets

1. Create a **private** GitHub repository and push this project:
   ```powershell
   git init
   git add .
   git commit -m "Initial PosterPilot setup"
   git branch -M main
   git remote add origin https://github.com/<YOUR_USER>/PosterPilot.git
   git push -u origin main
   ```
2. In your GitHub repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

   | Secret Name | Value |
   |---|---|
   | `GCP_PROJECT_ID` | Your Firebase/GCP project ID (e.g. `posterpilot-free`) |
   | `GOOGLE_SHEET_ID` | `1QugMLHwgkJO2o2SWw9ax1Glx9TQG9ZIxNBtZRly5YXY` |
   | `GDRIVE_FOLDER_ID` | `1xr4UjyUl0_SZkf54f7tOUK0cdOK0CxA_` |
   | `GMAIL_SENDER_EMAIL` | `rishitaseal1@gmail.com` |
   | `GCP_SA_KEY_JSON` | Full contents of the downloaded service account JSON key |
   | `GMAIL_OAUTH_JSON` | Full contents of `gmail_oauth_secret.json` |

---

## Step 5: Test with Dry-Run & Go Live

1. In GitHub → **Actions → PosterPilot Daily Delivery → Run workflow**:
   - Set **`dry_run`** = **`true`** and click **Run workflow**.
   - Check the workflow log to confirm Sheets, Google Drive, and Firestore connect cleanly without sending emails.
2. Once verified, your workflow is already scheduled via `.github/workflows/posterpilot.yml` (`cron: "30 16 * * *"` = **10:00 PM IST** every day).
3. Your non-technical operator can pause/resume delivery anytime by changing cell **`B2` (`PAUSE_DELIVERY`)** in the Google Sheet `Settings` tab between `FALSE` and `TRUE`.
