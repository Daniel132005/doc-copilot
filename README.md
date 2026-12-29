# DocCopilot — Copiloto Documental con RAG Híbrido, Guardrails y AWS

Copiloto documental orientado inicialmente a **normativa contable, fiscal y laboral** (y diseñado multi-dominio para incorporar una pestaña de **Runbooks técnicos**), construido con arquitectura de producción sobre **AWS + PostgreSQL (`pgvector`) + FastAPI + Next.js + GitHub Actions**.

## Arquitectura

```mermaid
flowchart LR
    U["Usuario (Next.js + TS)"] -->|"1. Pide Presigned URL"| API["FastAPI (Docker / AWS App Runner)"]
    U -->|"2. Sube PDF directo"| S3["AWS S3 (Bucket Privado)"]
    S3 -->|"3. Evento s3:ObjectCreated"| L["AWS Lambda (Ingesta Python)"]
    L -->|"Chunking + Embeddings"| LLM["API LLM / Embeddings"]
    L -->|"Guarda chunks + vectores"| DB[("PostgreSQL 16 + pgvector + tsvector")]
    U -->|"4. Pregunta (POST /ask)"| API
    API -->|"Guardrail entrada + Búsqueda Híbrida (RRF)"| DB
    API -->|"Contexto delimitado + Structured Output"| LLM
    API -->|"Verificación citas + Respuesta"| U
    API -.->|"Logs JSON"| CW["AWS CloudWatch"]
    L -.->|"Logs + DLQ SQS"| CW
```

## Estructura del Repositorio

```text
doc-copilot/
├── frontend/           # Next.js (App Router) + TypeScript + Tailwind CSS
├── backend/            # FastAPI + Pydantic v2 + psycopg + pytest
├── lambda_ingest/      # AWS Lambda event-driven (S3 -> chunking -> embeddings -> DB)
├── db/                 # Esquema SQL inicial (pgvector + tsvector + índices HNSW/GIN)
├── evals/              # Golden dataset y script de evaluación automatizada RAG
├── infra/              # Seguridad AWS Día 0 + plantillas IaC (Terraform / SAM)
├── docker-compose.yml  # PostgreSQL 16 + pgvector para desarrollo local
└── .github/workflows/  # CI (tests + linters + build) y CD (OIDC + ECR + AWS)
```

## Inicio Rápido (Fase 0 — Local)

1. Copia el archivo de variables de entorno:
   ```bash
   cp .env.example .env
   ```
2. Levanta PostgreSQL 16 con `pgvector`:
   ```bash
   docker compose up -d
   ```
3. Verifica la base de datos:
   ```bash
   docker compose exec db psql -U doccopilot -d doccopilot -c "\dt"
   ```

## Dominios Soportados
- `normativa` *(activo en MVP)*: leyes y providencias fiscales, contables y laborales (IVA, IGTF, retenciones, normativa laboral).
- `runbooks` *(expansión planificada)*: manuales técnicos, procedimientos de despliegue y resolución de incidentes.
