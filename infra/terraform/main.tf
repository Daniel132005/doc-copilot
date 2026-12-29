# ============================================================================
# DocCopilot — Esqueleto Terraform (Fase 4: Recursos AWS de bajo costo / Free Tier)
# Ejecutar recién en Fase 4 cuando tengas AWS CLI + credenciales IAM configuradas.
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

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "project_name" {
  type    = string
  default = "doc-copilot"
}

variable "bucket_suffix" {
  type        = string
  description = "Sufijo único global para el bucket S3 (ej. tu usuario o id)"
}

provider "aws" {
  region = var.aws_region
}

# 1. Bucket S3 privado para PDFs (subida vía Presigned URLs)
resource "aws_s3_bucket" "uploads" {
  bucket = "${var.project_name}-uploads-${var.bucket_suffix}"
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

# 2. Repositorios ECR privados para contenedores (Free Tier: 500 MB)
resource "aws_ecr_repository" "backend" {
  name                 = "${var.project_name}-backend"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_repository" "lambda_ingest" {
  name                 = "${var.project_name}-lambda-ingest"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

# 3. SQS Dead-Letter Queue (DLQ) para capturar eventos fallidos de Lambda
resource "aws_sqs_queue" "ingest_dlq" {
  name                      = "${var.project_name}-ingest-dlq"
  message_retention_seconds = 1209600 # 14 días
}

output "s3_bucket_name" {
  value = aws_s3_bucket.uploads.bucket
}

output "ecr_backend_url" {
  value = aws_ecr_repository.backend.repository_url
}

output "ecr_lambda_ingest_url" {
  value = aws_ecr_repository.lambda_ingest.repository_url
}

output "ingest_dlq_arn" {
  value = aws_sqs_queue.ingest_dlq.arn
}
