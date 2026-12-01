# ⚡ Hyperassist

**Plataforma de IA corporativa para una empresa de instalaciones eléctricas**: asistente RAG con control de acceso por rol, automatización documental y agentes, construida con criterios de producción (tests, evaluaciones automáticas, CI, observabilidad de coste y latencia).

> Empresa ficticia: *Instalaciones Eléctricas Tajo S.L.*, con sede en Extremadura — técnicos de campo, jefes de obra, administración y dirección consultan normativa (REBT), procedimientos de seguridad, tarifas y condiciones de contratación. Cada rol solo ve lo que le corresponde.

![CI](https://github.com/jclumbreras93/hyperassist/actions/workflows/ci.yml/badge.svg)

---

## ¿Por qué este dominio?

Antes de dedicarme al software trabajé como técnico electricista (baja y media tensión, centros de transformación, fotovoltaica). Elegí un dominio que conozco para que el proyecto resuelva **problemas de negocio reales** y no sea un "chat con PDFs" genérico:

- Un técnico en obra necesita la sección de un circuito o el procedimiento de seguridad **ya**, con la fuente citada.
- Administración maneja información confidencial (márgenes, condiciones de cobro) que **nunca** debe llegar a otros roles, tampoco a través de la IA.
- Cada consulta tiene un coste y una latencia que hay que medir y controlar.

## Estado del proyecto

| Fase | Contenido | Estado |
|---|---|---|
| 1 | RAG normativo con FastAPI + Qdrant, búsqueda híbrida, RBAC, citas, coste/latencia, tests, CI | ✅ |
| 2 | Agente de presupuestos (RAG + SQL + function calling) | 🔜 |
| 3 | Automatización documental: facturas/albaranes → extracción estructurada → PostgreSQL → flujo de aprobación | 🔜 |
| 4 | LLMOps: Langfuse, evaluación de respuestas (LLM-as-judge), detección de degradación, router de modelos, caché semántica | 🔜 |
| 5 | RGPD y AI Act: anonimización de PII, auditoría, modelo local; app iOS (SwiftUI) para técnicos | 🔜 |

## Arquitectura (fase 1)

```mermaid
flowchart LR
    U[Usuario<br/>X-API-Key] --> API[FastAPI]
    API --> AUTH[Auth + rol]
    AUTH --> PIPE[RAG pipeline]
    PIPE -->|embedding de la pregunta| LLM[(Proveedor LLM<br/>Mistral · OpenAI · Ollama)]
    PIPE -->|búsqueda híbrida<br/>filtrada por rol| Q[(Qdrant<br/>denso + disperso)]
    PIPE -->|contexto + prompt versionado<br/>salida JSON validada| LLM
    PIPE --> M[Métricas<br/>coste · tokens · latencia]
    DOCS[Docs Markdown/PDF<br/>+ front matter de acceso] -->|ingesta| ING[Chunking por encabezados<br/>→ embeddings] --> Q
```

### Decisiones técnicas

| Decisión | Por qué |
|---|---|
| **Búsqueda híbrida** (vectores densos + dispersos con IDF, fusión RRF en Qdrant) | Los embeddings captan el significado ("¿puedo poner un enchufe junto a la ducha?"), pero fallan con códigos exactos: `ITC-BT-25`, `C3`, `30 mA`, `2,5 mm²`. La parte léxica los recupera. Todo ocurre dentro de Qdrant, sin un índice BM25 aparte que sincronizar. |
| **Control de acceso en el retrieval**, no en la respuesta | El filtro por rol se aplica en *ambas* búsquedas dentro del motor vectorial: un fragmento no autorizado nunca entra en el prompt, así que el LLM no puede filtrarlo ni por error ni por *prompt injection*. Está cubierto por tests específicos. Seguro por defecto: un documento sin `access` no lo ve nadie. |
| **Chunking por estructura** (ruta de encabezados) + título en el texto embebido | Un fragmento como "Sección mínima 6 mm², 25 A" no dice de qué trata; con "ITC-BT-25 > C3 — Cocina y horno" sí. Mejora la recuperación y permite citas precisas. |
| **Salida estructurada validada con Pydantic** + reintento con el error | El modelo devuelve JSON (`answer`, `cited_sources`, `confidence`). Si no valida, se reintenta una vez explicándole el fallo. Las citas se contrastan con las fuentes realmente enviadas: no se aceptan citas inventadas. |
| **Sin contexto → no se llama al LLM** | Si el rol no tiene documentos relevantes, se responde directamente: coste 0 y cero riesgo de alucinación. |
| **Capa de proveedores propia** (httpx, formato OpenAI) | Mistral, OpenAI y Ollama comparten formato; cambiar de proveedor es configuración. Reintentos con backoff ante 429/5xx. Mistral por defecto: de los más baratos y alojado en la UE. |
| **Prompts versionados en ficheros** | `prompts/rag_answer_v2.yaml` (la v1 se conserva para comparar). La versión viaja en cada respuesta (`meta.prompt_version`) para poder comparar calidad entre versiones. |
| **Proveedor `fake` determinista** | Tests y CI sin red, sin coste y reproducibles. También permite probar la API sin clave. |
| **Fecha de revisión en cada documento** | Cada documento declara `updated`; la fecha viaja hasta el prompt y hasta las citas. El modelo prioriza la fuente más reciente y distingue la normativa vigente (REBT de 2002) de la reforma en tramitación (p. ej. diferenciales tipo A). |
| **Evaluación de recuperación como *quality gate*** | `evals/` mide hit rate@k y MRR sobre preguntas etiquetadas; el CI falla si baja del umbral. |

## Puesta en marcha

### Opción A — Docker (recomendada)

```bash
cp .env.example .env        # pon tu LLM_API_KEY de Mistral
docker compose up --build
```

### Opción B — Local, Qdrant en memoria

```bash
python3.12 -m venv .venv && source .venv/bin/activate   # requiere Python 3.12+
make install
cp .env.example .env        # pon tu LLM_API_KEY
make dev                    # http://localhost:8000/docs
```

¿Sin clave? `make demo` arranca con el proveedor `fake` (respuestas extractivas, coste 0).

Al arrancar con la colección vacía se indexan automáticamente los documentos de `data/docs/`.

### Probarlo

Usuarios de demostración (`data/users.yaml`): `demo-tecnico`, `demo-jefe-obra`, `demo-administracion`, `demo-direccion`.

```bash
curl -s -X POST localhost:8000/ask \
  -H "X-API-Key: demo-tecnico" -H "Content-Type: application/json" \
  -d '{"question": "Vivienda con aire acondicionado y 8 circuitos: ¿qué electrificación es y cuántos diferenciales necesito?"}'
```

Forma de la respuesta (ejemplo ilustrativo):

```jsonc
{
  "answer": "Es electrificación elevada, porque hay previsión de aire acondicionado [S1] ... al menos dos diferenciales de 30 mA [S2]",
  "confidence": "alta",
  "citations": [{ "id": "S1", "doc_id": "normativa/itc-bt-25-viviendas", "section": "... > Electrificación elevada", ... }],
  "meta": { "model": "mistral-small-latest", "prompt_version": "rag_answer_v2",
            "latency_ms": 1240, "retrieval_ms": 180, "prompt_tokens": 1650,
            "completion_tokens": 95, "cost_usd": 0.000305, "chunks_retrieved": 5 }
}
```

Prueba el control de acceso: pregunta "¿Cuánto cobramos la hora de oficial?" con `demo-tecnico` (no tiene acceso a la tarifa) y con `demo-administracion` (responde 32 €/h, citando la tarifa interna).

La tarifa de ejemplo se basa en el coste de mano de obra de la *Base de precios de la construcción de Extremadura 2026* (Junta de Extremadura) y en rangos de mercado de 2026.

### Endpoints

| Método | Ruta | Rol | Descripción |
|---|---|---|---|
| GET | `/health` | — | Estado, proveedor y nº de fragmentos indexados |
| GET | `/me` | cualquiera | Usuario y rol de la API key |
| POST | `/ask` | cualquiera | Pregunta → respuesta citada + coste y latencia |
| GET | `/search?q=` | cualquiera | Solo recuperación (sin LLM): depurar el RAG sin coste |
| POST | `/admin/ingest` | dirección | Reindexa `data/docs/` (idempotente) |
| GET | `/metrics` | dirección | Peticiones, tokens, coste total/medio, latencia p50/p95 |

## Calidad

```bash
make test    # tests unitarios, de API y de control de acceso
make lint
make eval    # hit rate@k y MRR de la recuperación
```

El CI (GitHub Actions, Python 3.12, 3.13 y 3.14) ejecuta lint, tests, la evaluación de recuperación con umbral mínimo y el build de la imagen Docker.

> Con el proveedor `fake` (embeddings léxicos) el hit rate@5 es 0,95: falla, por ejemplo, "¿Puedo llevarme la **furgoneta** a casa?" frente a un documento que dice "furgonetas". Con embeddings semánticos reales ese caso se resuelve: es justo lo que la evaluación debe hacer visible.

## Añadir documentos

Coloca un `.md` en `data/docs/<carpeta>/` con front matter:

```yaml
---
title: Procedimiento de trabajos en altura
access: [tecnico, jefe_obra, direccion]   # o [todos]
source: Procedimiento interno PRL-05
updated: 2026-12-01                       # fecha de la última revisión
---
```

Para PDFs, añade un `documento.pdf.yaml` al lado con los mismos campos. Después: `POST /admin/ingest`.

## Estructura

```
app/
├── main.py            # API FastAPI
├── config.py          # configuración por entorno
├── security.py        # API keys y roles
├── observability.py   # logs JSON y métricas
├── llm/               # proveedores (Mistral/OpenAI/Ollama/fake), precios
└── rag/               # texto, chunking, vectores dispersos, Qdrant, ingesta, pipeline
prompts/               # prompts versionados
data/docs/             # documentación de la empresa ficticia
evals/                 # conjunto etiquetado y evaluación de recuperación
tests/
```

## Versiones (revisadas el 1 de diciembre de 2026)

Python 3.12+ · FastAPI 0.165 · Pydantic 2.14 · qdrant-client 1.20 · Qdrant 1.20 · Mistral Small 4 (`mistral-small-latest`) y `mistral-embed`. Los precios de `app/llm/pricing.py` son los de la tarifa estándar de Mistral a esa fecha.

## Aviso

Los resúmenes normativos son material de ejemplo escrito para la demo. No sustituyen al texto oficial del REBT (RD 842/2002) publicado en el BOE. A 1 de diciembre de 2026 la reforma del REBT sigue en tramitación; cuando se publique hay que actualizar `data/docs/normativa/`.
