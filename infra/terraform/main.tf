# ============================================================================
# DocCopilot — Infraestructura AWS (Fase 4: Free Tier / Bajo Costo)
# NO incluye NAT Gateway, EKS ni OpenSearch (evita cargos fijos 24/7).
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

data "aws_caller_identity" "current" {}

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

variable "frontend_origin" {
  type        = string
  default     = "http://localhost:3000"
  description = "Origen CORS permitido para Presigned PUT URLs hacia S3"
}

variable "enable_lambda_resource" {
  type        = bool
  default     = false
  description = "Cambiar a true después de hacer el primer push de imagen a ECR"
}

variable "lambda_image_tag" {
  type        = string
  default     = "initial"
  description = "SHA tag inmutable de la imagen lambda_ingest en ECR"
}

provider "aws" {
  region = var.aws_region
}

locals {
  account_id = data.aws_caller_identity.current.account_id
}

# ----------------------------------------------------------------------------
# 1. Bucket S3 privado + Cifrado + CORS (Presigned PUT directo desde browser)
# ----------------------------------------------------------------------------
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

resource "aws_s3_bucket_cors_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id

  cors_rule {
    allowed_headers = ["Content-Type"]
    allowed_methods = ["PUT", "HEAD"]
    allowed_origins = [var.frontend_origin]
    max_age_seconds = 3000
  }
}

# ----------------------------------------------------------------------------
# 2. Repositorios ECR privados (tags inmutables + scan_on_push)
# ----------------------------------------------------------------------------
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

# ----------------------------------------------------------------------------
# 3. SQS Dead-Letter Queue (DLQ) + CloudWatch Log Group & Alarm
# ----------------------------------------------------------------------------
resource "aws_sqs_queue" "ingest_dlq" {
  name                      = "${var.project_name}-ingest-dlq"
  message_retention_seconds = 1209600 # 14 días
}

resource "aws_cloudwatch_log_group" "lambda_ingest" {
  name              = "/aws/lambda/${var.project_name}-ingest"
  retention_in_days = 14
}

resource "aws_cloudwatch_metric_alarm" "lambda_ingest_errors" {
  alarm_name          = "${var.project_name}-lambda-ingest-errors"
  alarm_description   = "Alerta cuando falla la Lambda de ingesta de PDFs"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 300
  statistic           = "Sum"
  threshold           = 1
  dimensions = {
    FunctionName = "${var.project_name}-ingest"
  }
}

# ----------------------------------------------------------------------------
# 4. Dos IAM Roles separados (Principio de Mínimo Privilegio)
# ----------------------------------------------------------------------------
resource "aws_iam_role" "api_role" {
  name = "${var.project_name}-api-role"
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
  name = "${var.project_name}-api-least-privilege"
  role = aws_iam_role.api_role.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "AllowPresignPutOnly"
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "${aws_s3_bucket.uploads.arn}/uploads/*"
      },
      {
        Sid      = "ReadSSMParameters"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter", "ssm:GetParameters"]
        Resource = "arn:aws:ssm:${var.aws_region}:${local.account_id}:parameter/${var.project_name}/*"
      }
    ]
  })
}

resource "aws_iam_role" "lambda_ingest_role" {
  name = "${var.project_name}-lambda-ingest-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "lambda_ingest_policy" {
  name = "${var.project_name}-lambda-ingest-least-privilege"
  role = aws_iam_role.lambda_ingest_role.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadUploadedPDFsOnly"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.uploads.arn}/uploads/*"
      },
      {
        Sid      = "WriteCloudWatchLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.lambda_ingest.arn}:*"
      },
      {
        Sid      = "SendFailuresToDLQ"
        Effect   = "Allow"
        Action   = ["sqs:SendMessage"]
        Resource = aws_sqs_queue.ingest_dlq.arn
      },
      {
        Sid      = "ReadSSMParameters"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter", "ssm:GetParameters"]
        Resource = "arn:aws:ssm:${var.aws_region}:${local.account_id}:parameter/${var.project_name}/*"
      }
    ]
  })
}

# ----------------------------------------------------------------------------
# 5. AWS Lambda + Trigger S3 (activar con enable_lambda_resource = true)
# ----------------------------------------------------------------------------
resource "aws_lambda_function" "ingest" {
  count         = var.enable_lambda_resource ? 1 : 0
  function_name = "${var.project_name}-ingest"
  role          = aws_iam_role.lambda_ingest_role.arn
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.lambda_ingest.repository_url}:${var.lambda_image_tag}"
  timeout       = 120
  memory_size   = 512

  dead_letter_config {
    target_arn = aws_sqs_queue.ingest_dlq.arn
  }

  depends_on = [aws_cloudwatch_log_group.lambda_ingest]
}

resource "aws_lambda_permission" "allow_s3" {
  count         = var.enable_lambda_resource ? 1 : 0
  statement_id  = "AllowExecutionFromS3Uploads"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.ingest[0].function_name
  principal     = "s3.amazonaws.com"
  source_arn    = aws_s3_bucket.uploads.arn
}

resource "aws_s3_bucket_notification" "pdf_uploaded" {
  count  = var.enable_lambda_resource ? 1 : 0
  bucket = aws_s3_bucket.uploads.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.ingest[0].arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "uploads/"
    filter_suffix       = ".pdf"
  }

  depends_on = [aws_lambda_permission.allow_s3]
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

output "api_role_arn" {
  value = aws_iam_role.api_role.arn
}

output "lambda_ingest_role_arn" {
  value = aws_iam_role.lambda_ingest_role.arn
}
