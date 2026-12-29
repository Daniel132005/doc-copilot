# ADR 0005 — Despliegue Público \$0 (Vercel + Render + Neon) e IaC AWS Validada con OpenTofu + LocalStack

- **Estado:** Aceptada
- **Fecha:** 2026-12-28

## Contexto
Se requería ofrecer una **demo pública verificable en vivo** sin asumir cargos fijos mensuales (\$5–\$7/mes de App Runner o \$32+/mes de NAT Gateway) ni exigir tarjeta de crédito durante la etapa de aprendizaje, manteniendo a la vez infraestructura AWS lista y probada como código.

## Decisión
- **Demo pública (\$0 / mes):**
  - **Frontend:** Vercel (`https://doc-copilot-eight.vercel.app`).
  - **Backend FastAPI (Docker):** Render Free (`https://doc-copilot-api.onrender.com`, `STORAGE_MODE=local`).
  - **Base de datos (`pgvector`):** Neon Free (`pgvector 0.8.7`).
- **Infraestructura AWS como Código (IaC):**
  - Stack listo para AWS real en [`infra/terraform/main.tf`](../../infra/terraform/main.tf) (S3 privado + CORS, ECR inmutable, SQS DLQ, CloudWatch Log Group + alarma y 2 IAM Roles separados).
  - Práctica y verificación real local usando **OpenTofu** (`ghcr.io/opentofu/opentofu:latest`) contra **LocalStack** ([`infra/tofu_localstack/main.tf`](../../infra/tofu_localstack/main.tf)), evitando bloqueos de descarga de `releases.hashicorp.com` (Caso #8 de la bitácora).

## Alternativas consideradas
- **Desplegar RDS + EKS + NAT Gateway en AWS:** innecesariamente costoso (>\$100/mes) para un portafolio o MVP.
- **No validar IaC por falta de cuenta AWS:** descartado; LocalStack + OpenTofu permitió ejecutar `init → plan → apply` real y verificar 11 recursos con `aws` CLI.

## Consecuencias / Trade-offs
- **Positivo:** URL pública en vivo con \$0 de costo, 11 recursos IaC validados localmente y migración directa a AWS real cambiando solo variables de entorno (`AWS_ENDPOINT_URL`).
- **Limitación aceptada:** en Render Free la primera petición tras 15 min de inactividad tarda ~30s (*cold wake-up*).
