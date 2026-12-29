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
