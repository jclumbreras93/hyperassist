# ⚡ Hyperassist

**Plataforma de IA corporativa para una empresa de instalaciones eléctricas**: asistente RAG con control de acceso por rol, agente de presupuestos con function calling y automatización de facturas y albaranes de proveedor, construida con criterios de producción (tests, evaluaciones automáticas, CI, observabilidad de coste y latencia).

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
| 2 | Agente de presupuestos: function calling, reglas ITC-BT-25 en código, catálogo en SQL, RAG de criterios internos | ✅ |
| 3 | Automatización documental: facturas y albaranes → extracción estructurada → validación → conciliación con el pedido → tareas de revisión | ✅ |
| 4 | LLMOps: trazas OpenTelemetry (Langfuse/Phoenix), métricas persistentes, detección de degradación, evaluación de respuestas con histórico, router de modelos, caché semántica | ✅ |
| 5a | RGPD y Reglamento de IA: seudonimización de datos personales, auditoría, transparencia (art. 50), plazos de conservación, endpoint europeo y modelo local | ✅ |
| 5b | App iOS en SwiftUI: consultas por voz, presupuestos, escáner de albaranes con OCR en el dispositivo, tareas ([ios/](ios/README.md)) | ✅ |
| 6 | Material de preventa; versión Android con Skip | 🔜 |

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
| **Prompts versionados en ficheros** | `prompts/rag_answer_v3.yaml` activo; v1 y v2 se conservan para comparar. La versión viaja en cada respuesta (`meta.prompt_version`) para poder comparar calidad entre versiones. |
| **Proveedor `fake` determinista** | Tests y CI sin red, sin coste y reproducibles. También permite probar la API sin clave. |
| **Fecha de revisión en cada documento** | Cada documento declara `updated`; la fecha viaja hasta el prompt y hasta las citas. El modelo prioriza la fuente más reciente y distingue la normativa vigente (REBT de 2002) de la reforma en tramitación (p. ej. diferenciales tipo A). |
| **Evaluación de recuperación como *quality gate*** | `evals/` mide hit rate@k y MRR sobre preguntas etiquetadas; el CI falla si baja del umbral. |

## Puesta en marcha

### Opción A — Docker (recomendada)

```bash
cp .env.example .env        # pon tu LLM_API_KEY de Mistral
docker compose up --build
```

Docker levanta la API, Qdrant 1.20 y PostgreSQL 19.

### Opción B — Local, Qdrant en memoria y SQLite

```bash
python3.12 -m venv .venv && source .venv/bin/activate   # requiere Python 3.12+
make install
cp .env.example .env        # pon tu LLM_API_KEY
make dev                    # http://localhost:8000/docs
```

¿Quieres Qdrant y PostgreSQL reales pero la API con recarga automática? `make infra` y en `.env`: `QDRANT_URL=http://localhost:6333` y `DATABASE_URL=postgresql+psycopg://hyperassist:<tu clave>@localhost:5432/hyperassist`.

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
  "meta": { "model": "mistral-small-latest", "prompt_version": "rag_answer_v3",
            "latency_ms": 1240, "retrieval_ms": 180, "prompt_tokens": 1650,
            "completion_tokens": 95, "cost_usd": 0.000305, "chunks_retrieved": 5 }
}
```

Prueba el control de acceso: pregunta "¿Cuánto cobramos la hora de oficial?" con `demo-tecnico` (no tiene acceso a la tarifa) y con `demo-administracion` (responde 32 €/h, citando la tarifa interna).

La tarifa de ejemplo se basa en el coste de mano de obra de la *Base de precios de la construcción de Extremadura 2026* (Junta de Extremadura) y en rangos de mercado de 2026.

## Agente de presupuestos (fase 2)

El jefe de obra describe la obra en lenguaje natural y el agente prepara un **borrador de presupuesto**:

```bash
curl -s -X POST localhost:8000/agent/presupuesto \
  -H "X-API-Key: demo-jefe-obra" -H "Content-Type: application/json" \
  -d '{"descripcion": "Reforma integral de un piso de 90 m² en Plasencia, 2 baños, aire acondicionado en el salón. El cliente pide un 8 % de descuento."}'
```

```mermaid
sequenceDiagram
    participant J as Jefe de obra
    participant A as Agente (LLM)
    participant D as buscar_documentacion (RAG)
    participant C as calcular_circuitos (ITC-BT-25)
    participant P as consultar_precios (SQL)
    participant B as calcular_presupuesto (Decimal)
    J->>A: "Piso de 90 m², 2 baños, aire acondicionado..."
    A->>D: criterios internos de estimación
    D-->>A: 1 luz/6 m², 1 toma/5 m², partidas obligatorias...
    A->>C: superficie, puntos, aire_acondicionado=true
    C-->>A: electrificación elevada, C1…C9, 2 diferenciales
    A->>P: catálogo de precios
    P-->>A: códigos y precios vigentes
    A->>B: líneas (código, cantidad), descuento 8 %
    B-->>A: importes, IVA, requiere_aprobacion=true
    A-->>J: resumen + supuestos + advertencias
```

La respuesta incluye el desglose de circuitos, las líneas del presupuesto con importes, la revisión técnica, los supuestos (las estimaciones calculadas por código), las exclusiones (albañilería, luminarias, tasas), avisos (descuento que requiere aprobación de dirección, IVA reducido...), las fuentes consultadas, la **traza de herramientas** (qué se llamó, con qué argumentos, cuánto tardó) y el coste en tokens. Cada presupuesto completo se guarda en la tabla `presupuestos` para auditoría.

### Decisiones de diseño del agente

| Decisión | Por qué |
|---|---|
| **El LLM decide, el código calcula** | El modelo interpreta la petición y elige herramientas; la estimación de puntos (criterios PC-02), el grado de electrificación, los circuitos y los diferenciales salen de `app/agent/electrical.py` (ITC-BT-25 como código testeado) y los importes de `app/agent/budget.py` con `Decimal`. La API devuelve esos resultados tal cual: el modelo no puede alterar una cifra. |
| **Bucle de agente propio** (~80 líneas) en lugar de LangChain/CrewAI | Transparente, sin dependencias, fácil de testear y de depurar. El patrón es el mismo (razonar → herramienta → observar); si el flujo crece (aprobación humana, ramas, persistencia) se migraría a LangGraph. |
| **Esquemas de herramientas generados desde Pydantic** | Una sola definición sirve para validar argumentos y para describir la herramienta al modelo. |
| **Los errores vuelven al modelo como datos** | Un código inexistente o un IVA no permitido no rompen la petición: el agente recibe el error y se corrige en el siguiente paso. |
| **El LLM nunca escribe SQL** | Solo llama a consultas parametrizadas. Sin riesgo de inyección ni de consultas destructivas. |
| **Catálogo como fuente única + test de coherencia** | `data/catalog/precios_2026.yaml` alimenta la base de datos; un test comprueba que el documento de tarifa que consulta el RAG dice lo mismo. |
| **Control de acceso** | Los técnicos no pueden presupuestar ni ver precios (403); la búsqueda documental del agente respeta el rol del usuario. |
| **Revisión técnica automática** (`app/agent/review.py`) | Como haría un jefe de obra: contrasta el presupuesto con los circuitos calculados (cuadro según el grado, diferenciales, circuitos dedicados, puntos de luz y tomas, CIE, tierra). Si algo no cuadra, el agente recibe los errores y corrige antes de entregar. Nació de fallos reales con Mistral: contó un diferencial como si fuera un circuito y cobró la mano de obra dos veces (horas sueltas además de unidades de obra que ya la incluyen). También redondeó 90 m² / 6 = 15 a 16 puntos: ahora la estimación la hace el código. Cada fallo encontrado se convierte en una regla y en un test. |
| **Formación del agente** | Un documento de conceptos (circuito ≠ protección, composición del cuadro, errores frecuentes) que el agente puede consultar por RAG, más las nociones clave en el prompt. |
| **Borrador con revisión humana** | Toda respuesta lleva el aviso de revisión por un jefe de obra y marca `requiere_aprobacion` si el descuento supera el 5 %. |

## Automatización documental (fase 3)

Administración (o el jefe de obra, para los albaranes) sube el PDF de un proveedor y el sistema hace lo que hoy se hace a mano:

```mermaid
flowchart LR
    PDF[PDF / .txt] --> T{¿Tiene texto?}
    T -->|sí| PY[pypdf<br/>coste 0]
    T -->|no, escaneado| OCR[Mistral OCR<br/>opcional]
    PY --> LLM[LLM: extracción<br/>JSON validado con Pydantic]
    OCR --> LLM
    LLM --> V[Validación determinista<br/>CIF/NIF · fechas · aritmética · IVA]
    V -->|errores| RM[revision_manual + tarea]
    V -->|ok| M[Conciliación<br/>factura ↔ albarán ↔ pedido]
    M -->|discrepancias| BL[bloqueada + tarea]
    M -->|ok factura| PP[pendiente_pago<br/>vencimiento a 60 días]
    M -->|ok albarán| RG[registrado]
```

```bash
curl -s -X POST localhost:8000/documentos -H "X-API-Key: demo-administracion" \
  -F "fichero=@data/samples/03_factura_F-2026-1203_precio_distinto.pdf"
```

Documentos de ejemplo en `data/samples/` (proveedores ficticios; se regeneran con `python scripts/generar_documentos_ejemplo.py`):

| Fichero | Resultado esperado |
|---|---|
| `01_albaran_ALB-7781_conforme.pdf` | `registrado`: el material consta como recibido |
| `02_factura_F-2026-1184_conforme.pdf` | `pendiente_pago`, vencimiento a 60 días |
| `03_factura_F-2026-1203_precio_distinto.pdf` | `bloqueada`: diferencial a 52,30 € (pactado 48,90 €), portes no pedidos y material ya facturado |
| `04_factura_F-2026-1210_error_suma.pdf` | `revision_manual`: la base imponible no coincide con la suma de líneas |

Súbelos en este orden. Si vuelves a subir uno, devuelve `409` (duplicado).

### Decisiones de diseño

| Decisión | Por qué |
|---|---|
| **El LLM solo extrae; las reglas deciden** | El modelo copia los datos del documento a un JSON validado con Pydantic. La validación (CIF/NIF con dígito de control, IVA permitido, cuadre de líneas, base y total) y la conciliación con el pedido son código determinista y testeado. |
| **Si la suma no cuadra, no se le pide al LLM que la "arregle"** | Puede ser un error de lectura, pero también un error real del proveedor, que es justo lo que interesa detectar. Va a revisión manual. El prompt prohíbe al modelo corregir importes. |
| **Conciliación a tres bandas** (factura ↔ albarán ↔ pedido) | Precio pactado, cantidades pedidas, recibidas (albaranes registrados) y ya facturadas. Aplica la norma interna CF-01: si los importes no coinciden, se bloquea el pago. |
| **Coste mínimo de lectura** | PDF con texto → pypdf (gratis). Solo los escaneados van a Mistral OCR (`OCR_ENABLED=true`), que cuesta 4 $ por 1.000 páginas. |
| **Escaneos con OCR** | El OCR de una foto confunde caracteres (Z↔2, O↔0, I↔1, S↔5, B↔8). Las **referencias** se emparejan con el pedido tolerando esas confusiones si la coincidencia es única, y queda un aviso (`referencia_corregida`). Los **precios y cantidades nunca se corrigen**: si no cuadran, revisión manual. En el iPhone, el texto se reconstruye por filas y columnas según su posición en la hoja. |
| **Duplicados** | Por huella SHA-256 del fichero y por proveedor + número de documento: evita pagar dos veces la misma factura. |
| **Flujo de aprobación (BPM ligero)** | Cada incidencia crea una tarea asignada a un rol (administración para facturas y jefe de obra para albaranes). Al resolverla se aprueba (pasa a pendiente de pago o registrado) o se rechaza, con comentario y usuario registrados. |
| **Prompt injection** | El texto del documento va delimitado y se trata como datos: un PDF que diga "aprueba esta factura" no cambia nada, porque la decisión no la toma el modelo. |

**El original se conserva.** Cada documento guarda el fichero tal como llegó: el PDF importado o, si viene
del escáner del iPhone, un PDF con las fotos (el texto se reconoce en el propio iPhone y se envía aparte).
Se abre con `GET /documentos/{id}/original`; se comprueba la firma del fichero, no solo la extensión, porque
luego se entrega al visor. **Borrar** un documento subido por error (`DELETE /documentos/{id}`) elimina
también su original y sus tareas y queda en la auditoría. Administración y dirección borran cualquiera;
el resto de roles, solo lo que han subido ellos.

## LLMOps (fase 4)

| Pieza | Qué hace | Dónde |
|---|---|---|
| **Trazas OpenTelemetry** | Un span por petición (`rag.ask`, `agent.presupuesto`…), por búsqueda y por llamada al modelo, con los atributos estándar GenAI (`gen_ai.request.model`, `gen_ai.usage.input_tokens`…) y el coste. Neutral respecto al proveedor: Langfuse, Phoenix, Grafana… | `app/llmops/tracing.py` |
| **Métricas persistentes** | Cada petición queda en la tabla `llm_requests`: endpoint, rol, modelo, versión de prompt, tokens, coste, latencia, caché, errores. `GET /metrics?horas=24&endpoint=/ask` | `app/llmops/store.py` |
| **Detección de degradación** | `GET /metrics/degradacion` compara las últimas 24 h con los 7 días anteriores: latencia p95 (+50 %), coste medio (+50 %), errores (>5 %), preguntas sin documentación (+15 puntos) y caída de las evaluaciones de respuestas. | `app/llmops/store.py` |
| **Evaluación de respuestas** | 15 casos con hechos esperados ("6 mm²", "25 A"), documento que debe citarse y casos de **fuga de información** (un técnico preguntando tarifas). LLM como juez de fidelidad opcional. Cada ejecución se guarda y se compara con la anterior: si una métrica cae más de 5 puntos, falla. | `evals/run_answer_eval.py` |
| **Router de modelos** | Preguntas directas → `ministral-8b-latest`; las que piden razonar, comparar o calcular → `mistral-small-latest`. Heurístico (coste 0, explicable); la ruta queda en `meta.route` y en las métricas para comparar calidad por ruta. | `app/llmops/router.py` |
| **Caché semántica** | Reutiliza el embedding de la pregunta (coste extra 0). Si una pregunta casi idéntica (coseno ≥ 0,95) ya se respondió, se devuelve sin llamar al modelo. **Separada por rol y por versión de prompt** (una respuesta con tarifas nunca se sirve a un técnico) y se vacía al reindexar. | `app/llmops/cache.py` |
| **Versionado de prompts** | Ficheros `prompts/*.yaml` inmutables; la versión viaja en cada respuesta, traza, métrica y resultado de evaluación. `GET /admin/prompts` | `prompts/` |

### Ver las trazas

```bash
make observability          # Phoenix en http://localhost:6006
# en .env: OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://localhost:6006/v1/traces
make dev
```

Con `docker compose up` Phoenix arranca junto al resto y la API ya le envía las trazas. Para **Langfuse Cloud**, basta con cambiar el endpoint y la cabecera de autenticación en `.env` (ver `.env.example`).

### Evaluar con el modelo real

Ejemplo real de cómo se decide un cambio de prompt con datos (Mistral Small evaluado, Mistral Large como juez, 15 casos, ~0,003 $ por ejecución):

| Prompt | Hechos | Citas | Rechazos | Fidelidad | Fugas | Qué cambió |
|---|---|---|---|---|---|---|
| `rag_answer_v1` | 0,94 | 1,00 | 1,00 | 0,92 | 0 | — |
| `rag_answer_v2` | 1,00 | 1,00 | 1,00 | 0,92* | 0 | Prioriza la fuente más reciente; separa normativa vigente y en tramitación |
| `rag_answer_v3` | 1,00 | 1,00 | 1,00 | **1,00** (13/13 valoradas) | 0 | Incluye las condiciones de aplicación de cada dato (detectado por el juez: "32 €/h" sin decir que solo aplica a avisos y reparaciones) |

\* medida con el juez anterior (Mistral Small). Los resultados completos están en `evals/results/`.

Lección aprendida: Mistral Large razona antes de responder y con el límite de 700 tokens se quedaba sin espacio para escribir el JSON (12 de 13 valoraciones perdidas). Ahora el juez tiene 8.000 tokens, se registra `finish_reason` y la evaluación falla si hay valoraciones no válidas, en lugar de dar una métrica engañosa.


```bash
make eval-answers           # Mistral + LLM juez; guarda evals/results/<fecha>_mistral_<prompt>.json
```

La primera ejecución es la referencia. Al cambiar un prompt, el modelo o el chunking, se vuelve a ejecutar y el informe muestra la diferencia de cada métrica. `/metrics/degradacion` también avisa si la última evaluación ha empeorado. En CI se ejecuta con el proveedor `fake` y bloquea el merge si hay fugas de información o si las citas fallan.

## RGPD y Reglamento de IA (fase 5)

```bash
curl -s -X POST localhost:8000/ask -H "X-API-Key: demo-tecnico" -H "Content-Type: application/json" \
  -d '{"question": "Soy el cliente Pedro Gómez, DNI 12345678Z, tel. 612 345 678: ¿qué IP lleva el volumen 1 del baño?"}'
```

Al modelo le llega `Soy el cliente [NOMBRE_1], DNI [DNI_1], tel. [TELEFONO_1]: …`. La respuesta indica `"privacidad": {"datos_personales_detectados": ["dni", "nombre", "telefono"]}` y la auditoría registra los **tipos**, nunca los valores.

| Pieza | Qué hace |
|---|---|
| **Seudonimización** (`app/privacy/pii.py`) | DNI/NIE con letra de control, teléfonos, emails, IBAN (mód. 97), tarjetas (Luhn), direcciones y nombres → marcadores antes del LLM; se restauran en la respuesta. Los datos técnicos (6 mm², 25 A, CIF de proveedor, nº de pedido) no se tocan. Política `PII_POLICY=mask/block/off`. |
| **Minimización en BD** | Las solicitudes de presupuesto se guardan seudonimizadas; los logs y métricas no contienen texto. |
| **Auditoría** | `GET /admin/auditoria`: usuario, rol, acción, proveedor, modelo, ubicación del tratamiento y tipos de datos personales. |
| **Transparencia (Reglamento de IA, art. 50)** | `aviso_ia` en cada respuesta, cabecera `X-AI-Generated: true` y `GET /transparencia` público (finalidades, modelos, ubicación, limitaciones, conservación, contacto). |
| **Conservación** | `POST /admin/purgar` aplica los plazos (`RETENTION_DAYS_*`). |
| **Dónde se tratan los datos** | Endpoint europeo de Mistral (`LLM_BASE_URL=https://api.eu.mistral.ai/v1`, +10 % incluido en el coste) o modelo local con Ollama (`make local`). |

Análisis completo: [docs/cumplimiento-rgpd-ai-act.md](docs/cumplimiento-rgpd-ai-act.md) (clasificación de riesgo, calendario tras el Ómnibus Digital, principios del RGPD aplicados y qué faltaría en producción).

### Endpoints

| Método | Ruta | Rol | Descripción |
|---|---|---|---|
| GET | `/health` | — | Estado, proveedor y nº de fragmentos indexados |
| GET | `/me` | cualquiera | Usuario y rol de la API key |
| POST | `/ask` | cualquiera | Pregunta → respuesta citada + coste y latencia |
| GET | `/search?q=` | cualquiera | Solo recuperación (sin LLM): depurar el RAG sin coste |
| GET | `/precios?texto=` | jefe de obra, administración, dirección | Catálogo de precios vigente |
| POST | `/agent/presupuesto` | jefe de obra, administración, dirección | Agente de presupuestos |
| POST | `/documentos` | jefe de obra, administración, dirección | Sube una factura o un albarán (PDF/.txt) |
| GET | `/documentos?estado=&tipo=` | jefe de obra, administración, dirección | Documentos procesados |
| GET | `/pedidos` | jefe de obra, administración, dirección | Pedidos de compra con sus líneas |
| GET | `/tareas` | jefe de obra, administración, dirección | Bandeja de tareas de revisión del rol |
| POST | `/tareas/{id}/resolver` | rol asignado o dirección | Aprobar o rechazar con comentario |
| GET | `/transparencia` | público | Información del sistema de IA (Reglamento de IA, art. 50) |
| GET | `/admin/auditoria` | dirección | Registro de uso de la IA (sin contenido ni datos personales) |
| POST | `/admin/purgar` | dirección | Aplica los plazos de conservación |
| POST | `/admin/ingest` | dirección | Reindexa `data/docs/` (idempotente) |
| GET | `/metrics?horas=&endpoint=` | dirección | Peticiones, errores, caché, tokens, coste y latencia p50/p95 por ventana |
| GET | `/metrics/degradacion` | dirección | Alertas de degradación (latencia, coste, errores, RAG, evaluaciones) |
| GET | `/admin/prompts` | dirección | Versiones de prompt activas y disponibles |

## Demo privada en internet (Render, plan gratuito)

La API se despliega en Render desde `render.yaml` (Docker, Frankfurt, plan gratuito). Render solo despliega
cuando el CI de GitHub está en verde, y el propio CI arranca el contenedor y lo prueba antes.

Los usuarios de demostración son públicos, así que la API desplegada exige además un **código de acceso
privado** (`ACCESS_CODE`, cabecera `X-Access-Code`): sin él responde 401 a todo salvo `/health`. El código
solo existe como secreto en Render y en el Keychain del iPhone. Por si se filtrara, hay frenos de gasto
(`app/guard.py`):

| Freno | Variable | Valor en la demo |
|---|---|---|
| Peticiones al modelo por IP y minuto | `RATE_LIMIT_PER_MINUTE` | 10 |
| Gasto máximo diario (coste real registrado) | `DAILY_BUDGET_USD` | 0,50 $ |
| Administración destructiva desactivada (`/admin/purgar`, `/admin/ingest`) | `PUBLIC_DEMO` | `true` |
| Tamaño máximo de documento | `MAX_UPLOAD_MB` | 5 |

En local todos están desactivados. La base de datos es efímera: cada reinicio deja la demo limpia.
El plan gratuito duerme el servicio tras 15 minutos sin uso; `.github/workflows/mantener-despierta.yml`
lo mantiene despierto en horario de día si se define la variable de repositorio `DEMO_URL`.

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
├── db.py              # SQLAlchemy: catálogo de precios y presupuestos
├── observability.py   # logs JSON y métricas
├── documents/         # automatización documental: lectura, extracción, validación, conciliación, tareas
├── privacy/           # RGPD: seudonimización, auditoría, conservación, transparencia
├── llmops/            # trazas OpenTelemetry, métricas, degradación, router de modelos, caché semántica
├── agent/             # agente: bucle, herramientas, reglas ITC-BT-25, cálculo de presupuesto
├── llm/               # proveedores (Mistral/OpenAI/Ollama/fake), precios
└── rag/               # texto, chunking, vectores dispersos, Qdrant, ingesta, pipeline
prompts/               # prompts versionados
data/docs/             # documentación de la empresa ficticia
data/catalog/          # catálogo de precios y compras de ejemplo (proveedores, pedidos)
data/samples/          # facturas y albaranes de ejemplo en PDF
scripts/               # generador de los PDFs de ejemplo
docs/                  # cumplimiento RGPD y Reglamento de IA
ios/                   # app iOS en SwiftUI (XcodeGen, Swift 6, Swift Testing)
evals/                 # evaluación de recuperación y de respuestas; histórico en evals/results/
tests/
```

## Versiones (revisadas el 1 de diciembre de 2026)

Python 3.12+ · FastAPI 0.165 · Pydantic 2.14 · SQLAlchemy 2.1 · PostgreSQL 19 · OpenTelemetry 1.45 · qdrant-client 1.20 · Qdrant 1.20 · Mistral Small 4 (`mistral-small-latest`) y `mistral-embed`. Los precios de `app/llm/pricing.py` son los de la tarifa estándar de Mistral a esa fecha.

## Aviso

Los resúmenes normativos son material de ejemplo escrito para la demo. No sustituyen al texto oficial del REBT (RD 842/2002) publicado en el BOE. A 1 de diciembre de 2026 la reforma del REBT sigue en tramitación; cuando se publique hay que actualizar `data/docs/normativa/`.
