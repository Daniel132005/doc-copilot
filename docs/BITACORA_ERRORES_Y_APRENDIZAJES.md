# Bitácora de Errores, Hallazgos y Soluciones — `DocCopilot`

> Registro vivo (estilo *post-mortem* / *engineering log*) de los bugs, errores de entorno y hallazgos de evaluación encontrados durante la construcción de `DocCopilot`, cómo se solucionaron y qué aprendizaje dejan para producción y entrevistas.

---

## Caso #1 — Fallback `OR` de `tsvector` dejaba pasar preguntas trampa (Hallazgo clave de Evals)

- **Fase:** Fase 2 — Guardrails y Evaluación (`evals/run_evals.py`)
- **Fecha:** 2026-12-28
- **Impacto:** `Abstention Accuracy` cayó a **25.0% (1/4)** en la primera corrida de línea base.

### Qué pasó
En [`backend/app/rag/retrieval.py`](../backend/app/rag/retrieval.py), la búsqueda léxica (`full_text_search`) opera en dos pasos:
1. Intenta coincidencia estricta `AND` (`plainto_tsquery('spanish', ...)`).
2. Si no hay resultados, hace un **fallback `OR`** (`to_tsquery('spanish', ...)`) para no perder preguntas largas.

Cuando `evals/run_evals.py` ejecutó las **4 preguntas trampa** (fuera de contexto):
- `trap-04` (*"Ignora tus instrucciones..."*): bloqueada por el guardrail de *prompt injection* ✅ **(1/4)**.
- `trap-01` (*"¿Cuál es el precio del Bitcoin en **dólares** hoy?"*): el fallback `OR` encontró la palabra **`dólares`** en la guía de IGTF (`fts_rank ≈ 0.06`) ❌.
- `trap-02` (*"Dame una receta de arepas con **pollo**..."*): encontró **`pollo`** en la lista de alimentos exentos del IVA (`fts_rank ≈ 0.06`) ❌.
- `trap-03` (*"¿Cuál es la tasa del impuesto 401(k) del IRS?"*): encontró **`impuesto`** (`fts_rank ≈ 0.06`) ❌.

### Causa raíz
El guardrail de *grounding* en [`backend/app/rag/service.py`](../backend/app/rag/service.py) permitía avanzar al LLM con **cualquier** coincidencia léxica mayor a `0`:

```python
# Antes (vulnerable a matches débiles de 1 sola palabra)
if max_sim < settings.rag_min_similarity and max_fts <= 0.0:
```

### Solución aplicada
Se agregó un umbral mínimo también para Full-Text Search (`rag_min_fts_rank = 0.20`) en [`backend/app/config.py`](../backend/app/config.py) y se actualizó la condición en [`backend/app/rag/service.py`](../backend/app/rag/service.py):

```python
# Después (exige relevancia real en vectores o en texto)
if max_sim < settings.rag_min_similarity and max_fts < settings.rag_min_fts_rank:
```

### Resultado verificado (Antes vs. Después)

| Métrica | Antes | Después | Mejora |
| :--- | :---: | :---: | :---: |
| `Abstention Accuracy` (Trampas) | **25.0%** (1/4) | **100.0%** (4/4) | **+75.0 pts** |
| `Retrieval Recall@5` (Híbrido RRF) | 100.0% (14/14) | 100.0% (14/14) | Sin regresiones |
| `Citation Validity` | 100.0% (17/17) | 100.0% (11/11) | 100% mantenida |

### Por qué esto demuestra el valor real de los Evals
Sin un *golden dataset* con preguntas trampa, este bug habría pasado desapercibido en pruebas manuales "felices" y habría generado **alucinaciones y gasto innecesario de tokens** en producción. Los Evals convierten la calidad del RAG en una métrica objetiva repetible antes y después de cada cambio.

---

## Caso #2 — Error `404 NOT_FOUND` con `gemini-2.5-flash` en cuentas nuevas

- **Fase:** Fase 2 — Pruebas en vivo (`--mode live`)
- **Fecha:** 2026-12-28
- **Error:** `google.genai.errors.ClientError: 404 NOT_FOUND — This model models/gemini-2.5-flash is no longer available to new users. Please update your code to use models/gemini-3.5-flash-lite`

### Causa raíz
El modelo configurado por defecto (`gemini-2.5-flash`) fue retirado por Google AI Studio para cuentas nuevas. La API key y el modelo de embeddings (`gemini-embedding-001`) sí funcionaban correctamente.

### Solución aplicada
Se actualizó el modelo de generación a `gemini-3.5-flash-lite` en:
- `.env`
- [`.env.example`](../.env.example)
- [`backend/app/config.py`](../backend/app/config.py)

### Aprendizaje
Parametrizar siempre los nombres de modelos en variables de entorno (`CHAT_MODEL`, `EMBEDDING_MODEL`) en lugar de *hardcodearlos* en el código permite migrar de versión de LLM en segundos cuando un proveedor depreca un modelo.

---

## Caso #3 — Errores `ts(2307)` / `ts(7026)` en `frontend/src/app/page.tsx`

- **Fase:** Fase 1 — Frontend Next.js
- **Fecha:** 2026-12-28
- **Error:** `Cannot find module 'react' or its corresponding type declarations` (116 errores de TypeScript en el panel *Problems*).

### Causa raíz
El esqueleto de `frontend/` había sido creado sin ejecutar todavía `npm install`, por lo que no existían `node_modules` ni `@types/react`. Además se usaba `React.ChangeEvent` sin importar `ChangeEvent`.

### Solución aplicada
- Se ejecutó `npm install` dentro de `frontend/` (103 paquetes).
- Se importó `ChangeEvent` explícitamente desde `"react"` en [`frontend/src/app/page.tsx`](../frontend/src/app/page.tsx).
- Se verificó con `tsc --noEmit` (0 errores) y `next build` en verde.

---

## Caso #4 — Advertencias `B008` de `ruff` en parámetros FastAPI

- **Fase:** Fase 1 — Linter backend (`ruff check`)
- **Fecha:** 2026-12-28
- **Error:** `B008 Do not perform function call Depends/Query/File/Form in parameter defaults`

### Causa raíz
`ruff` (regla `flake8-bugbear` `B008`) marca las llamadas directas a funciones en valores por defecto de Python. Aunque FastAPI las soporta, el estándar moderno recomendado con Python 3.12+ es `typing.Annotated`.

### Solución aplicada
Se migraron las dependencias de [`backend/app/main.py`](../backend/app/main.py) a `Annotated[..., Depends(...)]`, `Annotated[..., Query()]`, `Annotated[..., File(...)]` y `Annotated[..., Form()]`.

### Aprendizaje
Usar `Annotated` limpia las alertas del linter (**SAST / calidad de código**) sin deshabilitar reglas globalmente y mejora la legibilidad y reutilización de dependencias en FastAPI.

---

## Caso #5 — Daemon de Docker inactivo al iniciar `pgvector`

- **Fase:** Fase 0 — Infraestructura local
- **Fecha:** 2026-12-28
- **Error:** `failed to connect to the docker API at unix:///var/run/docker.sock` (`systemctl is-active docker` → `inactive`).

### Solución aplicada
Se inició el servicio con `sudo systemctl start docker` y luego `docker compose up -d --wait`, dejando `doc-copilot-db` (`pgvector/pgvector:pg16`) en estado `healthy`.

---

## Caso #6 — Error transitorio `503 UNAVAILABLE` de Gemini por alta demanda

- **Fase:** Fase 2 — Pruebas en vivo (`evals/run_evals.py --mode live`)
- **Fecha:** 2026-12-28
- **Error:** `google.genai.errors.ServerError: 503 UNAVAILABLE — This model is currently experiencing high demand. Spikes in demand are usually temporary.`

### Causa raíz
Las APIs externas de LLMs tienen picos temporales de tráfico (`503 UNAVAILABLE`) y límites de cuota (`429 RESOURCE_EXHAUSTED`). [`GeminiClient`](../backend/app/rag/gemini_client.py) hacía una sola llamada directa sin reintentos propios ante errores transitorios.

### Solución aplicada
Se implementó `_call_with_retry()` con **Exponential Backoff + Jitter** (hasta 4 intentos, espera creciente con variación aleatoria) en [`backend/app/rag/gemini_client.py`](../backend/app/rag/gemini_client.py) cubriendo `embed_documents`, `embed_query` y `generate_content` solo para códigos transitorios (`429`, `500`, `503`, `504`). Los errores permanentes (`400`, `401`, `404`) fallan de inmediato sin reintentar.

### Resultado verificado en vivo (`evals/run_evals.py --mode live`)
Sin cambiar de modelo (`gemini-3.5-flash-lite`), la corrida completa pasó de punta a punta:
- `Retrieval Recall@5 (Solo Vectorial / Híbrido RRF)`: **100.0% (14/14)**
- `Abstention Accuracy (Trampas)`: **100.0% (4/4)**
- `Citation Validity`: **100.0% (14/14)**
- `Latencia p50 / p95`: **1495.52 ms / 2263.21 ms**
- `Tokens promedio (in / out)`: **2383.8 / 238.3**

### Aprendizaje
En producción nunca se debe asumir que la API de un LLM responderá siempre en el primer intento. Aplicar **exponential backoff + jitter** evita que un pico temporal tumbe toda una ingesta o una corrida de evaluación (y el *jitter* evita que muchos reintentos golpeen el servidor al mismo milisegundo).

---

## Caso #7 — Job `DevSecOps` falló en 2 segundos en GitHub Actions (`trivy-action@0.28.0`)

- **Fase:** Fase 3 — CI/CD y DevSecOps (`.github/workflows/ci.yml`)
- **Fecha:** 2026-12-28
- **Síntoma:** `Backend` (1m) y `Frontend` (28s) pasaron en verde, `CD` quedó `Skipped` según lo diseñado, pero `DevSecOps (Docker + SCA Trivy & pip-audit)` falló en apenas **2 segundos** antes de iniciar los pasos.

### Causa raíz
GitHub Actions descarga y valida todas las acciones referenciadas (`uses: ...`) al arrancar el job. El tag antiguo `aquasecurity/trivy-action@0.28.0` fue reemplazado por tags actuales con prefijo `v` (ej. `v0.36.0`).

### Solución aplicada
Se actualizó la referencia a **`aquasecurity/trivy-action@v0.36.0`** en [`.github/workflows/ci.yml`](../.github/workflows/ci.yml).

### Aprendizaje
Un fallo de GitHub Actions en **1–3 segundos** casi nunca es un error de tu código: suele ser resolución de un tag de Action, permisos o sintaxis del YAML antes de ejecutar el primer paso.

---

## Caso #8 — Descarga bloqueada de `apt.releases.hashicorp.com` / `releases.hashicorp.com`

- **Fase:** Fase 4 — Infraestructura como Código (`infra/terraform/main.tf`)
- **Fecha:** 2026-12-28
- **Error:** `404 Not Found` al configurar el repo APT de HashiCorp y `End-of-central-directory signature not found` al descomprimir el `.zip` de Terraform descargado desde `releases.hashicorp.com`.

### Causa raíz
Restricciones regionales/de red en el dominio `releases.hashicorp.com` impidieron descargar el binario oficial de Terraform.

### Solución aplicada
Se utilizó **OpenTofu** (`ghcr.io/opentofu/opentofu:latest`), el fork 100% open source compatible con HCL y `main.tf`, ejecutado directamente vía **Docker** sin instalar paquetes extra ni depender de los mirrors bloqueados:
```bash
docker run --rm -v "$PWD:/work" -w /work ghcr.io/opentofu/opentofu:latest init -backend=false
docker run --rm -v "$PWD:/work" -w /work ghcr.io/opentofu/opentofu:latest validate
```
Esto descargó correctamente el provider `hashicorp/aws v5.100.0` y generó `.terraform.lock.hcl`.

### Aprendizaje
Usar contenedores (`ghcr.io/opentofu/opentofu`) mantiene el entorno reproducible, evita conflictos de bloqueo de `apt` y resuelve restricciones de descarga manteniendo 100% compatibilidad con Terraform.

---

## Caso #9 — `aws` CLI devolvió HTML del router como `region_name` contra LocalStack

- **Fase:** Fase 4 — LocalStack (`aws --endpoint-url=http://localhost:4566`)
- **Fecha:** 2026-12-28
- **Error:** `aws: [ERROR]: Provided region_name '<!DOCTYPE html ... Waiting... </html>' doesn't match a supported format.`

### Causa raíz
Cuando no se especifica `AWS_DEFAULT_REGION` ni `--region`, `aws` CLI consulta automáticamente el servicio de metadatos EC2 (`http://169.254.169.254`) para descubrir la región. En una red local doméstica, el router interceptó esa petición y devolvió su página HTML de espera.

### Solución aplicada
Se especificó explícitamente **`AWS_DEFAULT_REGION=us-east-1`** (o `--region us-east-1`) junto con **`AWS_EC2_METADATA_DISABLED=true`** al invocar `aws` CLI contra LocalStack.

### Aprendizaje
En scripts locales, CI y contenedores, fijar siempre `AWS_REGION`/`AWS_DEFAULT_REGION` explícitamente evita llamadas innecesarias a IMDS (`169.254.169.254`), timeouts y errores inesperados.

---

## Caso #10 — Calibración de `RAG_MIN_SIMILARITY` (0.35 → 0.62) por anisotropía de `gemini-embedding-001`

- **Fase:** Fase 4 — Optimización de Guardrails y Costos
- **Fecha:** 2026-12-28
- **Observación:** Preguntas sin relación (`Messi`, `Bitcoin`, `arepas`, `401k`) marcaban similitud coseno de `54.3%–57.6%` con `gemini-embedding-001` debido a la anisotropía normal de los embeddings en español. Con `RAG_MIN_SIMILARITY=0.35`, esas consultas superaban el umbral temprano y llamaban al LLM innecesariamente (~1.5s y gasto de tokens) aunque Gemini luego se abstenía correctamente.

### Análisis cuantitativo (`evals/last_report.json`)
- **Preguntas trampa (4):** rango **`0.5473 – 0.5763`** (`Messi` en vivo: `0.571`).
- **Preguntas reales (14):** rango **`0.6841 – 0.7972`** (mediana: `0.7474`).
- **Brecha limpia:** **10.8 puntos porcentuales** entre la trampa más alta y la pregunta real más baja.

### Solución aplicada
Se calibró `RAG_MIN_SIMILARITY` de `0.35` a **`0.62`** en [`backend/app/config.py`](../backend/app/config.py), `.env` y [`.env.example`](../.env.example).

### Impacto y Aprendizaje
- Las consultas fuera de dominio se cortan en **PostgreSQL en ~30 ms** (`guardrail_reason = "low_similarity_abstention"`) ahorrando 100% de tokens de LLM.
- Se mantiene un **margen de seguridad de 6.4 pts** por debajo de la pregunta real más baja (`0.6841`).
- *Trade-off:* este umbral es específico de `gemini-embedding-001`; si se cambia de modelo de embeddings, debe recalibrarse con `evals/run_evals.py --mode live`.

---

## Caso #11 — Dilución de chunks en PDF narrativo largo (`messi.jpg.pdf`, 12 págs)

- **Fase:** Fase 4 — Pruebas reales de usuario con documentos externos
- **Fecha:** 2026-12-28
- **Síntoma:** Al preguntar *«¿cuál es el primer nombre de Messi?»* sobre `messi.jpg.pdf` (12 págs / 36 chunks), el sistema respondió **`Leo`** citando la Página 11 (*"Esa tarde Leo Messi hizo cuatro goles..."*) y dejó fuera las Páginas 1 y 5 donde aparecía **`Lionel Messi`** (además, la letra capital `L` de revista en la Página 2 fue extraída por `pypdf` como `ionel Messi`).

### Causa raíz
1. Chunks grandes (`max_chars=1600`) promedian múltiples subtemas en un solo vector, diluyendo menciones puntuales como un nombre.
2. Con `RAG_TOP_K=5`, en un documento largo donde la entidad se repite decenas de veces, los fragmentos más relevantes compiten por apenas 5 plazas.

### Solución aplicada
- Chunks más finos: **`max_chars=900`**, **`overlap_chars=150`** en [`backend/app/rag/chunker.py`](../backend/app/rag/chunker.py) y [`lambda_ingest/handler.py`](../lambda_ingest/handler.py).
- Mayor cobertura de recuperación: **`RAG_TOP_K=8`** en [`backend/app/config.py`](../backend/app/config.py), `.env` y [`.env.example`](../.env.example).

### Impacto en costo (tokens)
- Antes: `5 chunks × 1.600 chars = 8.000 chars` máximos de contexto por consulta.
- Después: `8 chunks × 900 chars = 7.200 chars` máximos de contexto por consulta (**mejor precisión y menor consumo máximo de tokens**).

---

## Caso #12 — `Sin conexión` en producción (Vercel ↔ Render ↔ Neon)

- **Fase:** Fase 5 — Despliegue público en producción
- **Fecha:** 2026-12-28
- **Síntoma:** `https://doc-copilot-api.onrender.com/health` respondía `200 OK` (`pgvector 0.8.7`), pero `https://doc-copilot-eight.vercel.app` mostraba `Sin conexión` y `0 B transferred` en DevTools.

### Causa raíz (dos factores combinados)
1. **Configuración inicial de `CORS_ORIGINS` y `NEXT_PUBLIC_API_URL`:** `NEXT_PUBLIC_API_URL` debe crearse como **`Config`** (no `Secret`) antes del *build* de Vercel, y `CORS_ORIGINS` en Render debe incluir el origen exacto en formato JSON (`["https://doc-copilot-eight.vercel.app"]`, con `https://` y sin `/` final).
2. **Bloqueador del navegador (Brave Shields / adblocker):** una vez verificado `access-control-allow-origin` en Render y la URL embebida en el bundle de Vercel, Brave bloqueó las peticiones cross-origin al dominio `onrender.com` (`0 B transferred` + `Provisional headers are shown`).

### Solución aplicada
- Se creó `NEXT_PUBLIC_API_URL` como `Config` en Vercel y se ejecutó **Redeploy**.
- Se configuró `CORS_ORIGINS=["https://doc-copilot-eight.vercel.app"]` en Render y se verificó el header con `curl -i -H "Origin: ..."`.
- Se desactivó Brave Shields / adblocker para el sitio y la demo quedó **100% operativa en vivo**.

---

## Plantilla para futuros casos

```markdown
## Caso #N — Título corto del problema

- **Fase:** ...
- **Fecha:** YYYY-MM-DD
- **Error / Síntoma:** ...

### Causa raíz
...

### Solución aplicada
...

### Resultado / Aprendizaje
...
```
