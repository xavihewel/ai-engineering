# Estimator — Servicio IA de estimación de software

Servicio IA en FastAPI que estima proyectos de software a partir de un formulario tipado. Es la pieza Python del programa **Master en AI Engineering**: un endpoint pensado para ser consumido por un backend de negocio (Rails, Streamlit u otro), no por un usuario final.

A partir de la **Sesión 04** el contrato es deliberadamente estrecho:
- entrada tipada (`description` + tres enums),
- salida en texto libre,
- prompt fuera del código en templates Jinja2 versionados (`app/prompts/<use_case>/<version>/`).

La inteligencia adicional (output estructurado, guardrails, cache semántico) se construye encima de esta base en directo.

## Cómo levantar

### Con Docker (recomendado)

```bash
cd estimator
cp .env.example .env  # añade al menos OPENAI_API_KEY o ANTHROPIC_API_KEY
docker compose up --build
```

El servicio queda en `http://localhost:8000` (Swagger en `/docs`, health en `/health`). Redis arranca como servicio vecino para el cache exact-match del wrapper.

### Sin Docker

```bash
cd estimator
uv sync
uv run uvicorn app.main:app --reload
```

### Probar el endpoint

```bash
curl -X POST http://localhost:8000/api/v1/estimate \
  -H "Content-Type: application/json" \
  -d '{
    "description": "A small B2B SaaS to manage employee equipment loans across teams. Role-based access, audit trail, weekly digest.",
    "project_type": "web_saas",
    "detail_level": "medium",
    "output_format": "phases_table"
  }'
```

Respuesta:

```json
{
  "text": "| phase | duration_weeks | cost_eur | confidence_pct | …",
  "prompt_version": "v1"
}
```

### Cliente Streamlit

El cliente Streamlit es un formulario que construye el JSON y muestra el `text` recibido. Corre fuera de Docker y consume la API por HTTP:

```bash
cd estimator
uv run streamlit run streamlit_app.py
# Abrir http://localhost:8501
```

La URL del servicio se lee de `ESTIMATOR_API_BASE_URL` (default `http://localhost:8000`).

## Cómo testar

```bash
cd estimator
uv run pytest
```

La batería corre en milisegundos sin tocar APIs externas. Cubre cuatro categorías:

- `tests/test_schemas.py` — validaciones del `EstimationRequest` (longitudes, enums, campos obligatorios).
- `tests/test_prompts.py` — render del template `v1`: `description` aparece dentro de `<project_description>`, los bloques condicionales por `output_format` y `detail_level` solo se incluyen cuando aplica, y `StrictUndefined` falla early ante variables faltantes.
- `tests/test_estimate_endpoint.py` — endpoint con el wrapper LLM mockeado vía `app.dependency_overrides`: comprueba el contrato 200/422, que `system_prompt` y `user_message` viajan separados, y que la respuesta lleva `prompt_version="v1"`.
- `tests/test_llm_wrapper.py` y `tests/test_cache.py` — wrapper y cache de la Sesión 03, intactos.

## Estructura del proyecto

```
estimator/
├── app/
│   ├── main.py                        # FastAPI app, CORS, lifespan, /health
│   ├── config.py                      # Settings (Pydantic Settings, .env)
│   ├── dependencies.py                # Singletons cacheados: cache + LLMWrapper
│   ├── routers/
│   │   └── estimations.py             # POST /api/v1/estimate
│   ├── schemas/
│   │   └── estimation.py              # EstimationRequest, EstimationResponse, enums
│   ├── prompts/
│   │   ├── loader.py                  # Environment Jinja2 + render_estimation_prompt
│   │   └── estimation/
│   │       └── v1/
│   │           ├── system.j2          # rol + reglas + bloques condicionales + include
│   │           ├── user.j2            # bloque <project_description>
│   │           └── examples.j2        # few-shot examples
│   └── services/
│       ├── llm_wrapper.py             # LiteLLM Router con fallback y cost tracking
│       └── cache.py                   # Redis exact-match cache
├── tests/
│   ├── test_schemas.py
│   ├── test_prompts.py
│   ├── test_estimate_endpoint.py
│   ├── test_llm_wrapper.py
│   └── test_cache.py
├── streamlit_app.py                   # Formulario que consume /api/v1/estimate
├── Dockerfile                         # Multi-stage con uv
├── docker-compose.yml                 # Servicio IA + Redis
└── pyproject.toml
```

### Versionado de prompts

La estructura `app/prompts/<use_case>/<version>/` no es opcional: `v1/` ya existe desde el primer día porque versionar un prompt es la forma más barata de habilitar A/B testing y rollback en producción. Cuando una iteración del prompt se cocina, se crea `v2/` al lado y `render_estimation_prompt(request, version="v2")` lo recoge sin tocar router ni schemas.

Lo que vive **fuera** del template (en código): el contrato (`EstimationRequest`), el switch de versión y el wrapper. Todo lo demás (rol del modelo, reglas, ejemplos, formatos de salida, niveles de detalle) vive dentro del `.j2`. Si para cambiar el comportamiento del modelo hay que tocar Python, la separación está rota.

## Variables de entorno

| Variable | Default | Notas |
|---|---|---|
| `OPENAI_API_KEY` | — | Requerido al menos uno de los dos |
| `ANTHROPIC_API_KEY` | — | Requerido al menos uno de los dos |
| `PRIMARY_MODEL` | `gpt-4o-mini` | Modelo principal del Router |
| `FALLBACK_MODEL` | `claude-haiku-4-5-20251001` | Se usa si el primario falla |
| `REDIS_URL` | `redis://localhost:6379` | Cache exact-match |
| `CACHE_TTL` | `86400` | Segundos |
| `APP_ENV` | `development` | Controla el renderer de structlog |
| `ESTIMATOR_API_BASE_URL` | `http://localhost:8000` | Lo lee el cliente Streamlit |

`get_settings()` es un singleton cacheado con `lru_cache`: cualquier cambio en `.env` requiere reiniciar uvicorn (no basta con `--reload`).

---

## Sesión 5 — Memoria conversacional y adjuntos

A partir de la Sesión 05 el estimator deja de ser puramente transaccional y soporta **sesiones conversacionales**: el cliente puede refinar el alcance del proyecto a lo largo de varios turnos, subir documentos (PDF/Word) y el sistema recuerda el proyecto en curso entre llamadas. El endpoint `POST /api/v1/estimate` original se mantiene intacto para compatibilidad y para la demo transaccional.

### Endpoints nuevos

```
POST /sessions                              → 201 {"session_id": "<uuid>"}
GET  /sessions/{session_id}                 → 200 {session_id, message_count, max_turns, metadata}
POST /sessions/{session_id}/estimate        → 200 EstimationResponse
   (multipart/form-data: transcript, project_type, detail_level, output_format, attachments[])
```

Ejemplo end-to-end con httpie:

```bash
http POST :8000/sessions
# {"session_id": "abc-123"}

http -f POST :8000/sessions/abc-123/estimate \
  transcript="Queremos estimar un CRM llamado Nimbus en React + Postgres para el equipo de ventas." \
  project_type=web_saas detail_level=medium output_format=phases_table \
  attachments@spec.pdf

http GET :8000/sessions/abc-123
# Inspecciona el ProjectMetadata acumulado y el tamaño del historial.
```

Y un segundo turno reutilizando el mismo `session_id` sin repetir el contexto:

```bash
http -f POST :8000/sessions/abc-123/estimate \
  transcript="Añade un módulo de facturación con Stripe." \
  project_type=web_saas detail_level=medium output_format=phases_table
```

La respuesta del segundo turno integra Nimbus + React + Postgres + facturación porque el `<project_metadata>` se inyecta en el system prompt y el historial reciente viaja en el array `messages`.

### Decisiones de diseño

1. **Camino B para los adjuntos.** Extraemos el texto del PDF/Word **dentro del servicio IA** con `pypdf` y `python-docx`, lo recortamos a `MAX_ATTACHMENT_CHARS` y lo concatenamos al transcript con fences explícitos (`--- attachment: spec.pdf ---`). La alternativa (Camino A: subir el binario a la Files API de OpenAI o Anthropic) habría sido más corta de implementar pero acopla el wrapper a un proveedor multimodal concreto. Camino B mantiene `complete_structured_chat` agnóstico de proveedor (texto en, texto fuera vía LiteLLM Router + Instructor) y prepara el terreno para el chunking real de RAG en el módulo 3. La extracción es robusta a páginas corruptas (fallos por página se loguean y se ignoran) y a archivos vacíos.

2. **`project_metadata` con extractor LLM, no heurística.** Tras cada respuesta del estimador, una **segunda llamada** al LLM (modelo barato configurable vía `METADATA_EXTRACTOR_MODEL`, por defecto `gpt-4o-mini`) lee el último turno y devuelve un `ProjectMetadata` parcial vía Instructor. Lo fusionamos con el previo: campos escalares sobrescriben si vienen no-nulos, la lista de tecnologías se une case-insensitively. Se eligió el extractor LLM frente a una heurística regex porque el coste de una llamada con prompt corto es marginal y la robustez frente a paráfrasis del usuario es mucho mejor — y porque el curso enseña precisamente cómo construir estos pasos con LLMs. Si la llamada falla, se loguea y se conserva la metadata previa: la conversación no se cae por una extracción rota.

3. **Memoria en proceso, no Redis ni Postgres.** El `SessionStore` es un `dict` en memoria del worker FastAPI. La volatilidad (estado perdido al reiniciar el contenedor) es **intencional** para esta fase y está documentada en el docstring del store. La persistencia entre reinicios entra en el directo cuando hablemos de compresión de memoria con anclas.

4. **Cachés desactivadas en el path conversacional.** Cada turno depende del historial + metadata + adjuntos: dos transcripciones idénticas en sesiones distintas **no** son la misma llamada. El método nuevo `EstimationService.estimate_conversational` por tanto no consulta ni el cache exact-match ni el semántico, y `EstimationResponse.cached` siempre es `false` en este path. El endpoint transaccional original `POST /api/v1/estimate` sigue usando las dos cachés sin cambios.

5. **Ventana deslizante con `MAX_CONVERSATION_TURNS=6` por defecto.** El system prompt se regenera fresco cada turno desde el `ProjectMetadata` actual, así que no consume slot. Lo que llega al LLM en el turno N es: `[system_v2] + últimos N pares (user, assistant) + nuevo user`. Cuando el historial supera el tope, los pares más antiguos se descartan en bloque para preservar la alternancia de roles. El siguiente paso (resumen acumulativo + anclas) lo construimos en el directo.

### Variables de entorno nuevas

| Variable | Default | Notas |
|---|---|---|
| `MAX_CONVERSATION_TURNS` | `6` | Pares user+assistant que mantiene la ventana. |
| `MAX_ATTACHMENT_CHARS` | `60000` | Corte por archivo extraído. Trunca, no rechaza. |
| `METADATA_EXTRACTOR_MODEL` | `gpt-4o-mini` | Modelo de la segunda llamada por turno. |

### Tests del Paso 7

```bash
uv run pytest tests/test_sessions_metadata.py tests/test_sessions_attachments.py tests/test_sessions_window.py -v
```

Los tres tests son de integración con `TestClient`, un `FakeLLMWrapper` que captura cada llamada y devuelve resultados scripted, y un `SessionStore` aislado por test (sin singleton). Cubren los tres criterios del enunciado: dos turnos acumulan metadata, el contenido de un PDF llega al `messages` del LLM, y enviar más turnos que `MAX_CONVERSATION_TURNS` nunca infla el array de mensajes más allá del límite.

### Cliente Rails

El cliente Rails (`estimator-web/`) se adaptó al flujo conversacional con un nuevo controller `ChatSessionsController` (rutas `/chat_sessions`, root re-apuntado aquí), un panel lateral con el `ProjectMetadata` actual, multipart vía `faraday-multipart` y un botón "Nueva conversación" que destruye el mirror local y arranca una sesión limpia. El endpoint transaccional `EstimationsController` se mantiene operativo para la demo histórica.

## Sesión 7 — Pipeline de embeddings

Primer paso hacia la búsqueda semántica: convertir presupuestos históricos (JSON) en vectores. El módulo nuevo vive en `app/embedding_pipeline/` y expone un único endpoint. **No se persiste nada todavía** — los vectores se generan en memoria y se devuelven por HTTP; la persistencia en pgvector entra en la Sesión 08.

Piezas:

- `chunker.py` (`JSONStructuralChunker`) — chunking **estructural**: un componente del presupuesto = un chunk. A cada chunk se le antepone una cabecera de contexto del presupuesto padre (proyecto, sector, tecnología) para que no pierda la pista de a quién pertenece. Cuenta tokens con `tiktoken`.
- `embedder.py` (`OpenAIEmbedder`) — invoca `text-embedding-3-small` (1536 dims) en **batches** de 100, con reintento exponencial (1s/2s/4s) ante `RateLimitError` y logging por batch.
- `router.py` — orquesta `chunk → embed → stats`.

### Endpoint nuevo

```
POST /embeddings/ingest
  Input  (IngestRequest):  {"budgets": [ <Budget>, ... ]}
  Output (IngestResponse): {"chunks": [ <EmbeddedChunk>, ... ], "stats": {...}}
  200 OK · 422 validación Pydantic · 500 error de la API de embeddings (mensaje genérico, detalle en logs)
```

Aparece en Swagger (`http://localhost:8000/docs`) y se puede invocar desde ahí con el sample de datos.

Desde línea de comandos, alimentando los 15 presupuestos de ejemplo (`data/budgets_sample.json` es un array; el endpoint espera `{"budgets": [...]}`):

```bash
# httpie (envuelve el array en el campo "budgets")
http POST :8000/embeddings/ingest budgets:=@data/budgets_sample.json

# curl equivalente
curl -s -X POST http://localhost:8000/embeddings/ingest \
  -H 'Content-Type: application/json' \
  -d "{\"budgets\": $(cat data/budgets_sample.json)}" | python -m json.tool | head -40
```

Con el sample: 15 presupuestos → 52 chunks → ~4.1k tokens → coste estimado ~$0.00008.

### Script CLI `compare.py`

Sanity check de los embeddings: embebe dos textos y devuelve su similitud coseno (calculada a mano, sin numpy). Reutiliza `OpenAIEmbedder`.

```bash
# Fuera del contenedor (desde estimator/, con el .env cargado):
uv run python scripts/compare.py \
  --text-a "OAuth 2.0 authentication backend for fintech" \
  --text-b "JWT-based authorization service for banking app"

# Dentro del contenedor (scripts/ está bind-montado en docker-compose.yml):
docker compose exec estimator python scripts/compare.py \
  --text-a "..." --text-b "..."
```

Los resultados de las tres parejas de validación del enunciado están en [`app/embedding_pipeline/SANITY_CHECK.md`](app/embedding_pipeline/SANITY_CHECK.md).

### Dependencias y scope

- Nueva dependencia: `tiktoken>=0.7.0` (`openai` ya estaba desde Sesión 01). No se añade numpy/scikit-learn; la coseno es stdlib.
- **Fuera de scope** (lo veremos en directo): otras estrategias de chunking (recursive, semantic, hierarchical, late, contextual retrieval), comparativa de modelos de embeddings, enriquecimiento con LLM, persistencia vectorial y retrieval.

---

> Este proyecto forma parte del **Master en AI Engineering** y es la base sobre la que se construye en directo el resto de la Sesión 04 (output estructurado, guardrails, cache semántico) y de la Sesión 05 (compresión avanzada de memoria con anclas, tier dinámico, patrón Actor-Critic-Boss).

## Sesión 08 — Persistencia vectorial con pgvector

### Decisiones de diseño

**(a) Dos tablas (`documents` y `chunks`) en lugar de una.** Un presupuesto produce N chunks (en el corpus de ejemplo, 15 presupuestos generan 52 chunks). Con una sola tabla, la metadata del documento se duplicaría en cada fila, habría que mantenerla coherente en N filas y se perdería la integridad referencial. Con dos tablas y `ON DELETE CASCADE`, eliminar un presupuesto elimina automáticamente todos sus chunks.

**(b) `metadata` como JSONB en lugar de columnas.** La metadata estable que se consulta de forma estructurada (tipo de documento, tipo de chunk, fechas) va en columnas tipadas. La metadata variable o que el chunker puede enriquecer (tags, scope, tecnologías mencionadas) va en JSONB, en ambas tablas. El índice GIN `ix_chunks_metadata_gin` permite consultar por claves arbitrarias sin migrar el schema cada vez.

**(c) `cosine_distance` (operador `<=>`) y no L2 ni inner product.** Los embeddings de `text-embedding-3-small` están normalizados, así que coseno e inner product producen el mismo ranking. Usamos coseno por ser la convención más común en RAG y, sobre todo, para que cuando se añada el índice HNSW con `vector_cosine_ops` el operador de la query y la operator class del índice estén alineados. Si no lo están, Postgres ignora el índice sin avisar y cae a sequential scan.

**(d) Sin índice vectorial, deliberadamente.** Con el volumen del corpus de ejemplo (decenas de documentos, cientos de chunks) el sequential scan es aceptable: en `output_examples.txt` cada búsqueda tarda unos 170–180 ms, incluida la llamada a OpenAI para embedear la query. Esta latencia sin índice es la línea base para comparar cuando se añada HNSW.

### Adaptaciones respecto al enunciado

- El servicio se llama `estimator` (no `ai_service`) y los scripts viven en `scripts/`, que está montado en el contenedor. Se ejecutan desde `estimator/` con `docker compose exec -T estimator python scripts/query_examples.py > output_examples.txt`.
- La migración `0002_session8_vector_schema` se encadena a la `0001` existente de la Sesión 06, en lugar de crear una migración inicial nueva.
- Una capa async (`app/persistence/async_database.py`, con asyncpg) convive con la capa síncrona de la Sesión 06 (psycopg). La URL async se deriva de `DATABASE_URL` sustituyendo `+psycopg` por `+asyncpg`.
- El atributo ORM se llama `metadata_` y se mapea a la columna `metadata`, porque `metadata` es un nombre reservado en SQLAlchemy declarative.
- El embedder es síncrono y se invoca con `run_in_threadpool` para no bloquear el event loop.
- `scripts/ingest_sample.py` ingiere los 15 presupuestos de `data/budgets_sample.json` y trata el 409 como "ya ingerido".
- Limitación conocida: `ix_documents_source_path` no es único, así que dos ingestas concurrentes del mismo `source_path` podrían duplicar el documento. Una restricción `UNIQUE` lo resolvería.

### Observaciones sobre `output_examples.txt`

- Las queries 1 (componente directo) y 2 (reformulación) devuelven el mismo top-3 a distancias similares (~0,41–0,50): los embeddings capturan el significado y no solo las palabras.
- La query 3 (dominio distinto) no baja de 0,57 y devuelve proyectos parecidos pero irrelevantes (una app de reparto, no de reservas).
- La query 4 (ambigua) da un ranking plano (0,598–0,620) sin un match dominante.
- La query 5 (muy específica) da las distancias más altas (0,67–0,70): el corpus no contiene ninguna migración a microservicios con Kubernetes.
- La diferencia entre resultados relevantes (~0,41) e irrelevantes (~0,57) es estrecha, así que una distancia absoluta no basta para decidir si un resultado es bueno.

## Sesión 10 — Búsqueda híbrida y reranking

### Punto de partida

La rama `session-10` mencionada en el enunciado no existe en el repositorio público del curso y `lidr/session_10` es la solución oficial. Por ello, `session-10/pre-work` se creó desde `session-09/pre-work` y solo se trajeron de `lidr/session_10` los dos archivos que el enunciado indica como proporcionados: `app/generation/rag/retrieval/reranker.py` (wrapper del cross-encoder) y `verify_reranker.py`. Se añadieron la dependencia `sentence-transformers>=3.0` y el ajuste `RERANKER_MODEL=cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (multilingüe). `verify_reranker`: OK (relevante 2.9526 frente a irrelevante -9.0109).

### Paso 1 — Full-text en PostgreSQL

La migración `0003_session10_fts` añade la columna generada `content_tsv = to_tsvector('english', content) STORED` y el índice GIN `ix_chunks_content_tsv`. Aunque el enunciado dice que los presupuestos están en español, el contenido del corpus está en inglés (por ejemplo, «Project: Mobile banking API...»). Con `spanish`, `pasarela` dio 0 coincidencias y `payment` 4; con `english`, `payments` da 7 (funciona el stemming). La configuración de búsqueda de texto debe coincidir con el idioma del corpus (artículo 3); por eso las consultas del golden set están en inglés.

### Paso 2 — Rama léxica y fusión RRF

`app/search/retrieval.py` contiene `vector_search`, `lexical_search` y `hybrid_search`, y `app/search/fusion.py` implementa `reciprocal_rank_fusion` con `k=RRF_K=60`. La fusión usa posiciones, no puntuaciones, porque la distancia coseno y `ts_rank` no son comparables. El embedding y la consulta léxica se ejecutan concurrentemente con `asyncio.gather`; la consulta vectorial se ejecuta después porque un mismo `AsyncSession` no puede ejecutar dos consultas a la vez.

Como adaptación, `websearch_to_tsquery` unía todos los términos con AND y devolvía 0 resultados para consultas en lenguaje natural («payment gateway for an online store»: `hits=0`, híbrida igual a vectorial). La consulta léxica ahora une con OR los términos normalizados (`plainto_tsquery`, sustituyendo `&` por `|`) y `ts_rank` favorece los chunks que coinciden con más términos. Tras el cambio hubo 10 resultados léxicos y RECON-003 y FRAUD-002 entraron en el top-5.

### Paso 3 — Reranking

Se recupera un conjunto de `RETRIEVAL_CANDIDATE_POOL_SIZE=50` candidatos y después el cross-encoder conserva los `k` mejores (5). El modelo es un singleton y se ejecuta en un hilo de trabajo con `asyncio.to_thread`.

Se puede cambiar la configuración sin modificar código mediante `RETRIEVAL_SEARCH_MODE` (`vector` o `hybrid`) y `RERANKER_ENABLED` (por defecto `false`), o sobrescribirla en cada petición a `POST /search` con `search_mode` y `rerank`. Cuerpos para las cuatro configuraciones:

```json
{"query": "payment gateway for an online store", "k": 5, "search_mode": "vector", "rerank": false}
{"query": "payment gateway for an online store", "k": 5, "search_mode": "hybrid", "rerank": false}
{"query": "payment gateway for an online store", "k": 5, "search_mode": "vector", "rerank": true}
{"query": "payment gateway for an online store", "k": 5, "search_mode": "hybrid", "rerank": true}
```

Las líneas corresponden, respectivamente, a A, B, C y D.

### Paso 4 — Golden set y medición

`evals/golden_retrieval_s10.json` contiene cinco consultas: directa, difícil de e-commerce frente a pagos, términos exactos HL7/FHIR, alertas IoT conceptuales y una transcripción larga sobre farmacias. El criterio y los presupuestos relevantes están en el archivo.

Con el stack levantado, se ejecuta en el host desde `estimator/`: `python scripts/measure_retrieval_s10.py`. Se descarta una ejecución de calentamiento y se toma la mediana de tres ejecuciones, usando `search_time_ms` del servidor. La precisión@5 se calcula por posición de chunk con relevancia a nivel de presupuesto. Los resultados sin procesar se guardan en `evals/results_retrieval_s10.json`.

El techo depende de la consulta: con un único presupuesto relevante de 3–4 chunks, la precisión no puede superar 0,6–0,8. El techo medio es 0,84.

| Config | Búsqueda | Reranking | Precision@5 (media) | Latencia mediana (ms) | Rerank mediana (ms) |
| --- | --- | --- | ---: | ---: | ---: |
| A | Vectorial | No | 0.80 | 210 | — |
| B | Híbrida | No | 0.76 | 205 | — |
| C | Vectorial | Sí | 0.76 | 9690 | 9424 |
| D | Híbrida | Sí | 0.76 | 9661 | 9373 |

- B solo difiere de A en q4: elimina BUD-2024-015 y añade BUD-2024-003.
- C y D son idénticas porque el pool de 50 cubre 50 de los 52 chunks.
- En q2, el reranking elimina la trampa de pagos BUD-2024-003, pero añade BUD-2024-011, también irrelevante; en q4 añade BUD-2024-007.
- Ninguna configuración recupera BUD-2024-006 para q1, lo que podría indicar sesgo de anotación.
- La latencia del reranker (~9,4 s para 50 pares en CPU dentro de Docker en un Mac Intel) está muy por encima de las «decenas a pocos cientos de ms» del artículo.

### Paso 5 — Conclusiones

Usaríamos la configuración A (búsqueda vectorial sin reranking). En nuestro golden set obtiene la mejor precision@5 (0,80 frente a un techo alcanzable de 0,84) con una mediana de ~210 ms. La búsqueda híbrida no aporta: las consultas son descripciones conceptuales de proyecto y el corpus (15 presupuestos, 52 chunks, en inglés) apenas tiene identificadores exactos, que es donde el artículo 3 sitúa su ventaja; en q4 incluso cuela un presupuesto irrelevante (0,76). El reranking tampoco justifica su latencia en este caso de uso: añade ~9,4 s por consulta (unas 46 veces la base) en CPU dentro de Docker y no mejora ninguna consulta; en q2 cambia el presupuesto trampa de pagos por otro igual de irrelevante y en q4 pierde un acierto. Con un pool de 50 sobre 52 chunks reordena prácticamente todo el corpus, y la búsqueda vectorial ya deja arriba los relevantes. Con solo 5 consultas, una diferencia de 0,04 equivale a un chunk en una consulta y no es significativa: la conclusión no es que el reranking sea malo, sino que hoy no compensa. Lo dejamos implementado y desactivado por configuración, y lo reevaluaríamos si crece el corpus, si las consultas llegan en castellano o si se reduce su coste (pool más pequeño, textos más cortos o GPU).


