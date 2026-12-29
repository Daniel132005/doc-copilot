# DocCopilot — Copiloto Documental con RAG Híbrido, Guardrails y AWS

[![CI — Quality, Security & Tests](https://github.com/Daniel132005/doc-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/Daniel132005/doc-copilot/actions/workflows/ci.yml)
[![Live Demo](https://img.shields.io/badge/Demo-doc--copilot--eight.vercel.app-0d9488?style=flat)](https://doc-copilot-eight.vercel.app)

> **Demo en vivo:** [https://doc-copilot-eight.vercel.app](https://doc-copilot-eight.vercel.app) *(Frontend en Vercel · Backend Docker en Render · PostgreSQL `pgvector` en Neon — el primer wake-up de Render Free puede tardar ~30s).*

Copiloto documental orientado inicialmente a **normativa contable, fiscal y laboral** (y diseñado multi-dominio para incorporar una pestaña de **Runbooks técnicos**), construido con arquitectura de producción sobre **AWS + PostgreSQL (`pgvector`) + FastAPI + Next.js + GitHub Actions**.

## Arquitectura

```mermaid
flowchart LR
    U["Usuario (Next.js + TS)"] -->|"1. Pide Presigned URL"| API["FastAPI (Docker / AWS App Runner)"]
    U -->|"2. Sube PDF directo"| S3["AWS S3 (Bucket Privado)"]
    S3 -->|"3. Evento s3:ObjectCreated"| L["AWS Lambda (Ingesta Python)"]
    L -->|"Chunking + Embeddings"| LLM["API LLM / Embeddings (Gemini)"]
    L -->|"Guarda chunks + vectores"| DB[("PostgreSQL 16 + pgvector + tsvector")]
    U -->|"4. Pregunta (POST /ask)"| API
    API -->|"Guardrail entrada + Búsqueda Híbrida (RRF)"| DB
    API -->|"Contexto delimitado + Structured Output"| LLM
    API -->|"Verificación citas + Respuesta"| U
    API -.->|"Logs JSON"| CW["AWS CloudWatch"]
    L -.->|"Logs + DLQ SQS"| CW
```

## Resultados de Evaluación Automatizada (`evals/run_evals.py`)

Evaluación real sobre **18 casos** (14 preguntas de IVA/Facturación, IGTF y Nómina + 4 preguntas trampa / *prompt injection*) usando `gemini-embedding-001` y `gemini-3.5-flash-lite`:

| Métrica | Valor Real (`--mode live`) |
| :--- | :--- |
| **Retrieval Recall@5 (Solo Vectorial)** | **100.0%** (14/14) |
| **Retrieval Recall@5 (Híbrido RRF)** | **100.0%** (14/14) |
| **Abstention Accuracy (Trampas)** | **100.0%** (4/4) |
| **Citation Validity** | **100.0%** (14/14) |
| **Latencia p50 / p95** | **1495.52 ms / 2263.21 ms** |
| **Tokens promedio (in / out)** | **2383.8 / 238.3** |

## Estructura del Repositorio

```text
doc-copilot/
├── frontend/           # Next.js (App Router) + TypeScript + Tailwind CSS
├── backend/            # FastAPI + Pydantic v2 + psycopg + guardrails + pytest
├── lambda_ingest/      # AWS Lambda event-driven (S3 -> chunking -> embeddings -> DB)
├── db/                 # Esquema SQL inicial (pgvector + tsvector + índices HNSW/GIN)
├── data/sample_pdfs/   # 3 PDFs normativos de prueba (IVA, IGTF, Nómina)
├── evals/              # Golden dataset (18 casos) y script de métricas RAG
├── docs/               # Bitácora de errores, hallazgos y soluciones
├── infra/              # Checklist AWS Día 0, políticas IAM OIDC y Terraform
├── docker-compose.yml  # PostgreSQL 16 + pgvector para desarrollo local
└── .github/workflows/  # CI (tests + frontend + DevSecOps) y CD (OIDC + ECR + AWS)
```

## Inicio Rápido (Local)

1. Copia el archivo de variables de entorno y agrega tu `GEMINI_API_KEY`:
   ```bash
   cp .env.example .env
   ```
2. Levanta PostgreSQL 16 con `pgvector`:
   ```bash
   docker compose up -d
   ```
3. Inicia el backend:
   ```bash
   cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000
   ```
4. Inicia el frontend:
   ```bash
   cd frontend && npm install && npm run dev
   ```
5. Ejecuta la evaluación RAG (`--mode offline` cuesta \$0; `--mode live` usa Gemini):
   ```bash
   backend/.venv/bin/python evals/run_evals.py --mode live --ingest-samples
   ```

## Decisiones de Arquitectura (ADRs)

| ADR | Decisión | Estado |
| :--- | :--- | :---: |
| [ADR 0001](docs/adr/0001-hybrid-search-pgvector-sin-langchain.md) | Búsqueda híbrida (`pgvector` + `tsvector` + RRF) sin LangChain y tuning `900/150`, `top_k=8` | Aceptada |
| [ADR 0002](docs/adr/0002-presigned-urls-s3-lambda-dlq.md) | Subida vía S3 Presigned PUT URLs e ingesta asíncrona con Lambda + SQS DLQ | Aceptada |
| [ADR 0003](docs/adr/0003-guardrails-deterministas-y-umbral-062.md) | Guardrails deterministas en 3 capas y calibración empírica `RAG_MIN_SIMILARITY=0.62` | Aceptada |
| [ADR 0004](docs/adr/0004-oidc-github-actions-y-devsecops-ligero.md) | CI/CD con GitHub Actions OIDC y DevSecOps ligero (`Ruff`, `pip-audit`, `Trivy`) | Aceptada |
| [ADR 0005](docs/adr/0005-deploy-cero-costo-y-opentofu-localstack.md) | Demo pública \$0 (Vercel + Render + Neon) e IaC AWS validada con OpenTofu + LocalStack | Aceptada |

## Documentación Interna
- [Bitácora de Errores y Aprendizajes (12 casos reales)](docs/BITACORA_ERRORES_Y_APRENDIZAJES.md)
- [Infraestructura AWS y OIDC](infra/README.md)
