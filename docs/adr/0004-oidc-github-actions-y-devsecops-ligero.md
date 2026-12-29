# ADR 0004 — CI/CD con GitHub Actions OIDC y DevSecOps Ligero (Sin Llaves Estáticas)

- **Estado:** Aceptada *(CI activo; CD con OIDC preparado y en espera de cuenta AWS — ver [ADR 0005](0005-deploy-cero-costo-y-opentofu-localstack.md))*
- **Fecha:** 2026-12-28

## Contexto
Queríamos automatizar pruebas reales contra `pgvector`, compilación del frontend, seguridad de dependencias/contenedores y despliegue continuo a AWS sin pagar herramientas enterprise costosas (Black Duck / SonarQube dedicado) ni guardar credenciales AWS permanentes en GitHub Secrets.

## Decisión
- **CI ([`ci.yml`](../../.github/workflows/ci.yml)):** 3 jobs en paralelo en cada `push`/PR:
  - `backend`: service container `pgvector/pgvector:pg16`, aplica `db/init.sql`, corre `ruff` (SAST/lint) y `pytest` mockeando el LLM (\$0 costo).
  - `frontend`: `npm ci`, `tsc --noEmit` y `npm run build`.
  - `security-and-docker`: `pip-audit` (SCA Python) + build de ambos `Dockerfile` + **`aquasecurity/trivy-action@v0.36.0`** (SCA de imágenes Docker en `CRITICAL,HIGH`).
- **CD ([`cd.yml`](../../.github/workflows/cd.yml)) — *preparado para AWS*:** autenticación hacia AWS vía **GitHub OIDC** (`id-token: write`) asumiendo un IAM Role con políticas de mínimo privilegio ([`infra/iam/`](../../infra/iam/)) y tags Docker **`IMMUTABLE`** por SHA de commit (`${{ github.sha }}`).
  - *Estado actual:* no se despliega a AWS todavía (la demo pública corre en Vercel + Render + Neon mediante la integración nativa de GitHub). Mientras `AWS_DEPLOY_ROLE_ARN` no esté definido, `cd.yml` se omite limpiamente (`Skipped`).

## Alternativas consideradas
- **Guardar `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` en GitHub Secrets:** mayor riesgo ante filtraciones porque son credenciales de larga duración.
- **SonarQube self-hosted / Black Duck:** excelente en entornos corporativos grandes, pero excesivo en costo e infraestructura para un proyecto individual.

## Consecuencias / Trade-offs
- **Positivo:** cero llaves estáticas, cobertura SAST + SCA gratuita, trazabilidad exacta commit → imagen ECR → despliegue, y `cd.yml` se omite limpiamente mientras `AWS_DEPLOY_ROLE_ARN` no esté definido.
- **Limitación aceptada:** Trivy corre hoy en modo informativo (`exit-code: "0"`); en un entorno regulado debería pasar a `exit-code: "1"` como *Quality Gate* bloqueante.
