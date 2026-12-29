# Infraestructura AWS — Checklist Día 0 y Plan IaC

## Checklist de Seguridad y Costos (Obligatorio antes de crear recursos)
1. **Cuenta Root:** activar MFA y **no** generar ni usar Access Keys de Root.
2. **AWS Budgets:** crear 2 alertas de presupuesto:
   - Alerta temprana: **\$1 USD**
   - Alerta límite: **\$5 USD**
3. **IAM (Mínimo Privilegio):**
   - Usuario de desarrollo acotado para `aws cli` local.
   - Rol separado para **API (App Runner)**: solo `s3:PutObject` en `uploads/*` y lectura de parámetros SSM.
   - Rol separado para **Lambda Ingesta**: solo `s3:GetObject`, CloudWatch Logs y `sqs:SendMessage` a la DLQ.
   - Rol **GitHub OIDC** para `cd.yml` (sin `AWS_ACCESS_KEY_ID` estáticas en GitHub Secrets).
4. **Servicios a EVITAR mientras aprendes** (cobran por hora 24/7):
   - NAT Gateway (~\$32/mes), EKS (~\$72/mes), OpenSearch gestionado, RDS grande encendido sin usar.

## IaC (`terraform/`)
En `infra/terraform/main.tf` tienes el esqueleto inicial con los recursos principales de la Fase 4:
- Bucket S3 privado (`Block all public access`)
- Repositorios ECR (`backend` y `lambda_ingest`)
- Cola SQS DLQ para eventos fallidos de Lambda

## GitHub Actions OIDC (`infra/iam/` + `.github/workflows/cd.yml`)
1. Crea el Identity Provider OIDC en AWS IAM (`https://token.actions.githubusercontent.com`, audience `sts.amazonaws.com`).
2. Crea un IAM Role (`doc-copilot-github-deploy`) con:
   - Trust policy: `infra/iam/github_oidc_trust_policy.json` (reemplaza `<AWS_ACCOUNT_ID>`).
   - Permissions policy: `infra/iam/github_deploy_policy.json` (reemplaza `<AWS_ACCOUNT_ID>` y `<AWS_REGION>`).
3. En GitHub → **Settings → Secrets and variables → Actions → Variables**, agrega:
   - `AWS_DEPLOY_ROLE_ARN` *(activa automáticamente `cd.yml` en cada merge a `main`)*
   - `AWS_REGION` (ej. `us-east-1`)
   - `LAMBDA_FUNCTION_NAME` *(opcional, una vez creada en Fase 4)*
   - `APP_RUNNER_SERVICE_ARN` *(opcional, una vez creado en Fase 4)*
