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
