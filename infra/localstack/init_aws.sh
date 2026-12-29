#!/usr/bin/env bash
set -euo pipefail

BUCKET="${S3_BUCKET_NAME:-doc-copilot-uploads-dev}"
REGION="${AWS_DEFAULT_REGION:-us-east-1}"

echo "[localstack-init] Creando bucket S3 privado: ${BUCKET} (${REGION})"
awslocal s3api create-bucket --bucket "${BUCKET}" --region "${REGION}" || true

echo "[localstack-init] Configurando CORS para Presigned PUT desde localhost:3000"
awslocal s3api put-bucket-cors \
  --bucket "${BUCKET}" \
  --cors-configuration '{
    "CORSRules": [
      {
        "AllowedOrigins": ["http://localhost:3000"],
        "AllowedMethods": ["PUT", "HEAD", "GET"],
        "AllowedHeaders": ["*"],
        "MaxAgeSeconds": 3000
      }
    ]
  }'

echo "[localstack-init] Creando cola SQS DLQ: doc-copilot-ingest-dlq"
awslocal sqs create-queue \
  --queue-name doc-copilot-ingest-dlq \
  --attributes MessageRetentionPeriod=1209600 || true

echo "[localstack-init] Guardando parámetro de prueba en SSM Parameter Store"
awslocal ssm put-parameter \
  --name "/doc-copilot/environment" \
  --value "localstack" \
  --type "String" \
  --overwrite || true

echo "[localstack-init] Recursos locales listos:"
awslocal s3 ls
awslocal sqs list-queues
