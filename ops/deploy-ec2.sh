#!/bin/bash
set -euo pipefail

if [ "$#" -ne 9 ]; then
  echo "usage: deploy-ec2.sh REGION ENVIRONMENT ECR_IMAGE ARTIFACT_BUCKET QUEUE_URL API_LOG_GROUP WORKER_LOG_GROUP CORS_ORIGIN COMPOSE_S3_URI" >&2
  exit 2
fi

AWS_REGION="$1"
ENVIRONMENT_NAME="$2"
ECR_IMAGE="$3"
ARTIFACT_BUCKET="$4"
SQS_QUEUE_URL="$5"
API_LOG_GROUP="$6"
WORKER_LOG_GROUP="$7"
CORS_ORIGIN="$8"
COMPOSE_S3_URI="$9"
RUNTIME_PATH="/${ENVIRONMENT_NAME}/runtime"
INSTALL_DIR="/opt/finalyst"

parameter() {
  aws ssm get-parameter \
    --region "$AWS_REGION" \
    --name "${RUNTIME_PATH}/$1" \
    --with-decryption \
    --query 'Parameter.Value' \
    --output text
}

mkdir -p "$INSTALL_DIR"
cd "$INSTALL_DIR"
aws s3 cp "$COMPOSE_S3_URI" docker-compose.cloud.yml --region "$AWS_REGION"

NIM_API_KEY="$(parameter NIM_API_KEY)"
POSTGRES_PASSWORD="$(parameter POSTGRES_PASSWORD)"
SECRET_KEY="$(parameter SECRET_KEY)"

umask 077
{
  printf 'APP_NAME=Finalyst\n'
  printf 'DEBUG=false\n'
  printf 'SECRET_KEY=%s\n' "$SECRET_KEY"
  printf 'CORS_ORIGINS=%s\n' "$CORS_ORIGIN"
  printf 'ALLOWED_EXTENSIONS=pdf,xlsx,xls,csv\n'
  printf 'ECR_IMAGE=%s\n' "$ECR_IMAGE"
  printf 'AWS_REGION=%s\n' "$AWS_REGION"
  printf 'ARTIFACT_BUCKET=%s\n' "$ARTIFACT_BUCKET"
  printf 'SQS_QUEUE_URL=%s\n' "$SQS_QUEUE_URL"
  printf 'API_LOG_GROUP=%s\n' "$API_LOG_GROUP"
  printf 'WORKER_LOG_GROUP=%s\n' "$WORKER_LOG_GROUP"
  printf 'POSTGRES_PASSWORD=%s\n' "$POSTGRES_PASSWORD"
  printf 'NIM_API_KEY=%s\n' "$NIM_API_KEY"
  printf 'NIM_BASE_URL=https://integrate.api.nvidia.com/v1\n'
  printf 'NIM_MODEL=nvidia/nemotron-3-super-120b-a12b\n'
  printf 'NIM_FALLBACK_MODEL=nvidia/nemotron-3-nano-30b-a3b\n'
  printf 'NIM_REQUEST_TIMEOUT_SECONDS=60\n'
  printf 'NIM_FINANCIAL_TEMPERATURE=0.1\n'
} > .env.cloud

registry="${ECR_IMAGE%%/*}"
aws ecr get-login-password --region "$AWS_REGION" \
  | docker login --username AWS --password-stdin "$registry"
docker compose --env-file .env.cloud -f docker-compose.cloud.yml pull
docker compose --env-file .env.cloud -f docker-compose.cloud.yml up -d --remove-orphans
docker image prune -f

for attempt in $(seq 1 30); do
  if curl --fail --silent http://localhost:8000/api/health/ready >/dev/null; then
    echo "Finalyst deployment is ready"
    exit 0
  fi
  sleep 10
done

docker compose --env-file .env.cloud -f docker-compose.cloud.yml ps
docker compose --env-file .env.cloud -f docker-compose.cloud.yml logs --tail=100 api worker
exit 1
