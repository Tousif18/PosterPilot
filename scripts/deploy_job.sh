#!/usr/bin/env bash
set -euo pipefail

# Build container image via Cloud Build and deploy the Cloud Run Job.
# Usage:
#   export GCP_PROJECT_ID="your-project-id"
#   export GCS_BUCKET_NAME="your-unique-posters-bucket"
#   export GOOGLE_SHEET_ID="your-spreadsheet-id"
#   bash scripts/deploy_job.sh

: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID before running this script}"
: "${GCS_BUCKET_NAME:?Set GCS_BUCKET_NAME before running this script}"
: "${GOOGLE_SHEET_ID:?Set GOOGLE_SHEET_ID before running this script}"

GCP_REGION="${GCP_REGION:-asia-south1}"
ARTIFACT_REPO="${ARTIFACT_REPO:-posterpilot}"
JOB_NAME="${JOB_NAME:-posterpilot}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
IMAGE_URI="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/${ARTIFACT_REPO}/${JOB_NAME}:${IMAGE_TAG}"

RUNNER_SA_EMAIL="${RUNNER_SA_EMAIL:-posterpilot-runner@${GCP_PROJECT_ID}.iam.gserviceaccount.com}"
SCHEDULER_SA_EMAIL="${SCHEDULER_SA_EMAIL:-posterpilot-scheduler@${GCP_PROJECT_ID}.iam.gserviceaccount.com}"

GCS_POSTER_PREFIX="${GCS_POSTER_PREFIX:-}"
EVENTS_SHEET_RANGE="${EVENTS_SHEET_RANGE:-Events!A:H}"
SETTINGS_SHEET_RANGE="${SETTINGS_SHEET_RANGE:-Settings!A:B}"
FIRESTORE_COLLECTION="${FIRESTORE_COLLECTION:-poster_deliveries}"
GMAIL_SENDER_EMAIL="${GMAIL_SENDER_EMAIL:-rishitaseal1@gmail.com}"
GMAIL_SECRET_ID="${GMAIL_SECRET_ID:-posterpilot-gmail-oauth}"
TIMEZONE="${TIMEZONE:-Asia/Kolkata}"
DRY_RUN="${DRY_RUN:-false}"
DELIVERY_PAUSED="${DELIVERY_PAUSED:-false}"
FAIL_ON_PARTIAL_ERROR="${FAIL_ON_PARTIAL_ERROR:-true}"
LOG_LEVEL="${LOG_LEVEL:-INFO}"

echo "Building and pushing container image: ${IMAGE_URI}"
STAGING_DIR="gs://${GCS_BUCKET_NAME}/_cloudbuild_staging"
gcloud builds submit --project "${GCP_PROJECT_ID}" \
  --gcs-source-staging-dir="${STAGING_DIR}" \
  --tag "${IMAGE_URI}" .
gcloud storage rm -r "${STAGING_DIR}" >/dev/null 2>&1 || true

ENV_VARS=(
  "GCP_PROJECT_ID=${GCP_PROJECT_ID}"
  "GCS_BUCKET_NAME=${GCS_BUCKET_NAME}"
  "GCS_POSTER_PREFIX=${GCS_POSTER_PREFIX}"
  "GOOGLE_SHEET_ID=${GOOGLE_SHEET_ID}"
  "EVENTS_SHEET_RANGE=${EVENTS_SHEET_RANGE}"
  "SETTINGS_SHEET_RANGE=${SETTINGS_SHEET_RANGE}"
  "FIRESTORE_COLLECTION=${FIRESTORE_COLLECTION}"
  "GMAIL_SENDER_EMAIL=${GMAIL_SENDER_EMAIL}"
  "GMAIL_SECRET_ID=${GMAIL_SECRET_ID}"
  "TIMEZONE=${TIMEZONE}"
  "DRY_RUN=${DRY_RUN}"
  "DELIVERY_PAUSED=${DELIVERY_PAUSED}"
  "FAIL_ON_PARTIAL_ERROR=${FAIL_ON_PARTIAL_ERROR}"
  "LOG_LEVEL=${LOG_LEVEL}"
  "LOG_JSON=true"
)
ENV_VARS_JOINED=$(IFS=, ; echo "${ENV_VARS[*]}")

echo "Deploying Cloud Run Job: ${JOB_NAME} (${GCP_REGION})"
gcloud run jobs deploy "${JOB_NAME}" \
  --project="${GCP_PROJECT_ID}" \
  --region="${GCP_REGION}" \
  --image="${IMAGE_URI}" \
  --service-account="${RUNNER_SA_EMAIL}" \
  --tasks=1 \
  --max-retries=1 \
  --task-timeout=10m \
  --memory=512Mi \
  --cpu=1 \
  --set-env-vars="${ENV_VARS_JOINED}"

echo "Granting roles/run.invoker on ${JOB_NAME} to ${SCHEDULER_SA_EMAIL}..."
gcloud run jobs add-iam-policy-binding "${JOB_NAME}" \
  --project="${GCP_PROJECT_ID}" \
  --region="${GCP_REGION}" \
  --member="serviceAccount:${SCHEDULER_SA_EMAIL}" \
  --role="roles/run.invoker" >/dev/null

echo ""
echo "Deployment complete!"
echo "Test safely with an ad-hoc dry-run execution:"
echo "  gcloud run jobs execute ${JOB_NAME} --region=${GCP_REGION} --update-env-vars=DRY_RUN=true --wait"
