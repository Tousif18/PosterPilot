#!/usr/bin/env bash
set -euo pipefail

# Create or update the daily 10:00 PM IST Cloud Scheduler trigger for PosterPilot.
# Usage:
#   export GCP_PROJECT_ID="your-project-id"
#   bash scripts/setup_scheduler.sh

: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID before running this script}"

GCP_REGION="${GCP_REGION:-asia-south1}"
JOB_NAME="${JOB_NAME:-posterpilot}"
SCHEDULER_JOB_NAME="${SCHEDULER_JOB_NAME:-posterpilot-daily-10pm-ist}"
SCHEDULER_SA_EMAIL="${SCHEDULER_SA_EMAIL:-posterpilot-scheduler@${GCP_PROJECT_ID}.iam.gserviceaccount.com}"

RUN_URI="https://run.googleapis.com/v2/projects/${GCP_PROJECT_ID}/locations/${GCP_REGION}/jobs/${JOB_NAME}:run"

if gcloud scheduler jobs describe "${SCHEDULER_JOB_NAME}" \
  --project="${GCP_PROJECT_ID}" \
  --location="${GCP_REGION}" >/dev/null 2>&1; then
  echo "Updating existing Cloud Scheduler job: ${SCHEDULER_JOB_NAME}"
  gcloud scheduler jobs update http "${SCHEDULER_JOB_NAME}" \
    --project="${GCP_PROJECT_ID}" \
    --location="${GCP_REGION}" \
    --schedule="0 22 * * *" \
    --time-zone="Asia/Kolkata" \
    --uri="${RUN_URI}" \
    --http-method=POST \
    --oauth-service-account-email="${SCHEDULER_SA_EMAIL}"
else
  echo "Creating Cloud Scheduler job: ${SCHEDULER_JOB_NAME}"
  gcloud scheduler jobs create http "${SCHEDULER_JOB_NAME}" \
    --project="${GCP_PROJECT_ID}" \
    --location="${GCP_REGION}" \
    --schedule="0 22 * * *" \
    --time-zone="Asia/Kolkata" \
    --uri="${RUN_URI}" \
    --http-method=POST \
    --oauth-service-account-email="${SCHEDULER_SA_EMAIL}"
fi

echo "Cloud Scheduler configured for 0 22 * * * (Asia/Kolkata)."
