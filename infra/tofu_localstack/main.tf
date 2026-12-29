# ============================================================================
# DocCopilot — Práctica de OpenTofu (IaC) contra LocalStack ($0, sin tarjeta)
# Crea S3 + CORS, SQS DLQ, CloudWatch Log Group, SSM y 2 IAM Roles reales.
# ============================================================================

terraform {
  required_version = ">= 1.7.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region                      = "us-east-1"
  access_key                  = "test"
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  s3_use_path_style           = true

  endpoints {
    s3   = "http://127.0.0.1:4566"
    sqs  = "http://127.0.0.1:4566"
    iam  = "http://127.0.0.1:4566"
    logs = "http://127.0.0.1:4566"
    ssm  = "http://127.0.0.1:4566"
    sts  = "http://127.0.0.1:4566"
  }
}

locals {
  prefix = "doc-copilot-tofu"
}

# 1. Bucket S3 privado + bloqueo público + cifrado + CORS
resource "aws_s3_bucket" "uploads" {
  bucket = "${local.prefix}-uploads"
}

resource "aws_s3_bucket_public_access_block" "uploads" {
  bucket                  = aws_s3_bucket.uploads.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_cors_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  cors_rule {
    allowed_headers = ["Content-Type"]
    allowed_methods = ["PUT", "HEAD"]
    allowed_origins = ["http://localhost:3000"]
    max_age_seconds = 3000
  }
}

# 2. Cola SQS Dead-Letter Queue (DLQ)
resource "aws_sqs_queue" "ingest_dlq" {
  name                      = "${local.prefix}-ingest-dlq"
  message_retention_seconds = 1209600
}

# 3. CloudWatch Log Group (retención 14 días)
resource "aws_cloudwatch_log_group" "lambda_ingest" {
  name              = "/aws/lambda/${local.prefix}-ingest"
  retention_in_days = 14
}

# 4. Parámetro en SSM Parameter Store
resource "aws_ssm_parameter" "mode" {
  name  = "/doc-copilot/iac-engine"
  type  = "String"
  value = "opentofu-localstack"
}

# 5. Dos IAM Roles separados (principio de mínimo privilegio)
resource "aws_iam_role" "api_role" {
  name = "${local.prefix}-api-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "tasks.apprunner.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "api_policy" {
  name = "${local.prefix}-api-least-privilege"
  role = aws_iam_role.api_role.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject"]
      Resource = "${aws_s3_bucket.uploads.arn}/uploads/*"
    }]
  })
}

resource "aws_iam_role" "lambda_role" {
  name = "${local.prefix}-lambda-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "lambda_policy" {
  name = "${local.prefix}-lambda-least-privilege"
  role = aws_iam_role.lambda_role.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.uploads.arn}/uploads/*"
      },
      {
        Effect   = "Allow"
        Action   = ["sqs:SendMessage"]
        Resource = aws_sqs_queue.ingest_dlq.arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.lambda_ingest.arn}:*"
      }
    ]
  })
}

output "s3_bucket" {
  value = aws_s3_bucket.uploads.bucket
}

output "sqs_dlq_url" {
  value = aws_sqs_queue.ingest_dlq.url
}

output "api_role_arn" {
  value = aws_iam_role.api_role.arn
}

output "lambda_role_arn" {
  value = aws_iam_role.lambda_role.arn
}

output "cloudwatch_log_group" {
  value = aws_cloudwatch_log_group.lambda_ingest.name
}
