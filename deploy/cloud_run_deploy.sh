#!/usr/bin/env bash
set -euo pipefail

# Optional Google Cloud Run Job deployment in Seoul (asia-northeast3)
# Advantages: Korean IP avoids overseas throttling on Naver Finance / OpenDART, free-tier friendly.
# Prerequisites: gcloud auth login && gcloud config set project <YOUR_PROJECT_ID>

PROJECT_ID="${GCP_PROJECT_ID:-YOUR_GCP_PROJECT_ID}"
REGION="asia-northeast3"
JOB_NAME="skhynix-daily-factor-review"
IMAGE="gcr.io/${PROJECT_ID}/${JOB_NAME}:latest"

echo "Building container image ${IMAGE}..."
gcloud builds submit --tag "${IMAGE}" .

echo "Creating/updating Cloud Run Job ${JOB_NAME} in ${REGION}..."
gcloud run jobs deploy "${JOB_NAME}" \
  --image "${IMAGE}" \
  --region "${REGION}" \
  --memory 1Gi \
  --cpu 1 \
  --task-timeout 300s \
  --max-retries 1

echo "Scheduling daily run at 16:35 KST (Mon-Fri) via Cloud Scheduler..."
gcloud scheduler jobs create http "${JOB_NAME}-schedule" \
  --location "${REGION}" \
  --schedule "35 16 * * 1-5" \
  --time-zone "Asia/Seoul" \
  --uri "https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/${JOB_NAME}:run" \
  --http-method POST \
  --oauth-service-account-email "${PROJECT_ID}@appspot.gserviceaccount.com" || true

echo "Done! Trigger manual verification with:"
echo "  gcloud run jobs execute ${JOB_NAME} --region ${REGION} --wait"
