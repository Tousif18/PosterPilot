#!/usr/bin/env bash
set -euo pipefail

# Provision core GCP resources and least-privilege IAM roles for PosterPilot.
# Usage:
#   export GCP_PROJECT_ID="your-project-id"
#   export GCS_BUCKET_NAME="your-unique-posters-bucket"
#   bash scripts/setup_gcp.sh

: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID before running this script}"
: "${GCS_BUCKET_NAME:?Set GCS_BUCKET_NAME before running this script}"

GCP_REGION="${GCP_REGION:-asia-south1}"
FIRESTORE_LOCATION="${FIRESTORE_LOCATION:-asia-south1}"
ARTIFACT_REPO="${ARTIFACT_REPO:-posterpilot}"
RUNNER_SA_NAME="${RUNNER_SA_NAME:-posterpilot-runner}"
SCHEDULER_SA_NAME="${SCHEDULER_SA_NAME:-posterpilot-scheduler}"
GMAIL_SECRET_ID="${GMAIL_SECRET_ID:-posterpilot-gmail-oauth}"

RUNNER_SA_EMAIL="${RUNNER_SA_NAME}@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
SCHEDULER_SA_EMAIL="${SCHEDULER_SA_NAME}@${GCP_PROJECT_ID}.iam.gserviceaccount.com"

echo "Configuring gcloud project: ${GCP_PROJECT_ID}"
gcloud config set project "${GCP_PROJECT_ID}"

echo "Enabling required Google Cloud APIs..."
gcloud services enable \
  run.googleapis.com \
  cloudscheduler.googleapis.com \
  firestore.googleapis.com \
  storage.googleapis.com \
  secretmanager.googleapis.com \
  sheets.googleapis.com \
  gmail.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com

echo "Ensuring Cloud Storage bucket gs://${GCS_BUCKET_NAME} exists..."
if ! gcloud storage buckets describe "gs://${GCS_BUCKET_NAME}" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://${GCS_BUCKET_NAME}" \
    --location="${GCP_REGION}" \
    --uniform-bucket-level-access
fi

echo "Ensuring Firestore Native database exists..."
if ! gcloud firestore databases describe --database="(default)" >/dev/null 2>&1; then
  gcloud firestore databases create \
    --database="(default)" \
    --location="${FIRESTORE_LOCATION}" \
    --type="firestore-native"
fi

echo "Ensuring Artifact Registry repository ${ARTIFACT_REPO} exists..."
if ! gcloud artifacts repositories describe "${ARTIFACT_REPO}" \
  --location="${GCP_REGION}" >/dev/null 2>&1; then
  gcloud artifacts repositories create "${ARTIFACT_REPO}" \
    --repository-format=docker \
    --location="${GCP_REGION}" \
    --description="PosterPilot container images"
fi

echo "Ensuring service accounts exist..."
if ! gcloud iam service-accounts describe "${RUNNER_SA_EMAIL}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${RUNNER_SA_NAME}" \
    --display-name="PosterPilot Cloud Run Job Runner"
fi

if ! gcloud iam service-accounts describe "${SCHEDULER_SA_EMAIL}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${SCHEDULER_SA_NAME}" \
    --display-name="PosterPilot Cloud Scheduler Invoker"
fi

echo "Granting least-privilege IAM roles to ${RUNNER_SA_EMAIL}..."
gcloud storage buckets add-iam-policy-binding "gs://${GCS_BUCKET_NAME}" \
  --member="serviceAccount:${RUNNER_SA_EMAIL}" \
  --role="roles/storage.objectViewer" >/dev/null

gcloud projects add-iam-policy-binding "${GCP_PROJECT_ID}" \
  --member="serviceAccount:${RUNNER_SA_EMAIL}" \
  --role="roles/datastore.user" >/dev/null

gcloud projects add-iam-policy-binding "${GCP_PROJECT_ID}" \
  --member="serviceAccount:${RUNNER_SA_EMAIL}" \
  --role="roles/logging.logWriter" >/dev/null

echo "Ensuring Secret Manager secret ${GMAIL_SECRET_ID} exists..."
if ! gcloud secrets describe "${GMAIL_SECRET_ID}" >/dev/null 2>&1; then
  gcloud secrets create "${GMAIL_SECRET_ID}" --replication-policy="automatic"
fi

gcloud secrets add-iam-policy-binding "${GMAIL_SECRET_ID}" \
  --member="serviceAccount:${RUNNER_SA_EMAIL}" \
  --role="roles/secretmanager.secretAccessor" >/dev/null

echo ""
echo "Setup complete!"
echo "IMPORTANT: Share your Google Sheet (Viewer access) with:"
echo "  ${RUNNER_SA_EMAIL}"
echo "And upload the Gmail OAuth JSON secret to Secret Manager:"
echo "  gcloud secrets versions add ${GMAIL_SECRET_ID} --data-file=gmail_oauth_secret.json"
