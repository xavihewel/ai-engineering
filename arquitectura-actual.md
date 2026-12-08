# Diagnóstico arquitectónico — Sesión 09 (pre-work)

> Plantilla del entregable. Rellena las cuatro secciones obligatorias y guarda el resultado como
> `arquitectura-actual.md` en la raíz del repositorio. Tus observaciones van en español; los
> comandos, payloads y nombres de campo van en inglés.

---

## 1. Diagrama de la arquitectura actual

> Las tres capas (frontend, backend de negocio, servicio IA) con los módulos del servicio IA que
> existen al cierre de Sesión 08. Baja un nivel en el servicio IA y marca **dónde acaba** lo
> implementado. No dibujes lo que falta — eso es la sección 4.

```mermaid
flowchart LR
  U((Usuario)) --> WEB
  subgraph L1["Frontend + Backend de negocio — estimator-web (Rails)"]
    WEB["Vistas"] --> SVC["services/estimator_ai/*_client"]
  end
  subgraph L3["Servicio IA — estimator (FastAPI :8000)"]
    EST["POST /api/v1/estimate<br/>POST /sessions/{id}/estimate(-acb)"] --> GEN["prompts/estimation + critic<br/>(LLM)"]
    ING["POST /api/v1/ingestion/runs"] --> INGM["ingestion/<br/>(loaders, parsers, cleaning, pii)"]
    EMB["POST /embeddings/ingest"] --> PIPE["embedding_pipeline/<br/>chunker + embedder"]
    SRCH["POST /search"] --> SRCHM["search/<br/>cosine_distance top-k"]
  end
  SVC -->|"transcripción / descripción"| EST
  SVC -->|"source_name"| ING
  PIPE -->|"chunks + vector(1536)"| PG[("Postgres + pgvector<br/>documents / chunks")]
  SRCHM -->|"query embedding"| PG
  SRCHM -.->|"chunks + distance<br/>⛔ aquí acaba: nadie los consume"| X[" "]
  GEN -->|"estimación sin contexto histórico"| SVC
  PIPE --> OAI(["OpenAI embeddings"])
  GEN --> LLM(["OpenAI LLM"])
```

**Dónde acaba lo implementado.** El servicio IA tiene dos caminos que no se tocan: (1) la estimación (`/api/v1/estimate`, `/sessions/{id}/estimate`), que Rails sí invoca y que pasa la transcripción directamente al LLM con los prompts `estimation` y `critic`; y (2) la búsqueda semántica de S08 (`/embeddings/ingest`, `/search`), que persiste y recupera chunks de presupuestos históricos en pgvector, pero que ningún cliente invoca y cuyo resultado no llega al prompt de estimación. El flujo se corta en la flecha discontinua: los chunks recuperados no se consumen. La carpeta `ai-service/` de la raíz no forma parte de ningún `docker-compose.yml` y se omite.

---

## 2. Trace anotado de `02_ambiguous.txt`

> Trace manual a través del sistema tal como está. Para cada paso: la llamada ejecutada, la
> respuesta cruda y un comentario de una o dos frases.

### Paso 1 — Embeber la transcripción completa

Ningún endpoint actual devuelve el vector (`/embeddings/ingest` lo persiste y `/search` lo usa internamente), así que se invoca directamente el módulo de embeddings del servicio (`OpenAIEmbedder.embed_one`) desde un cliente de una línea, sin modificar el código.

```bash
docker compose exec -T estimator python -c "import sys,math; from openai import OpenAI; from app.embedding_pipeline.embedder import OpenAIEmbedder, MODEL; t=sys.stdin.read(); v=OpenAIEmbedder(OpenAI()).embed_one(t); print('model:', MODEL); print('chars:', len(t)); print('dimension:', len(v)); print('norm:', round(math.sqrt(sum(x*x for x in v)), 6)); print('first:', v[0]); print('last:', v[-1])" < ../examples/transcripts/02_ambiguous.txt | tee ../examples/trace/01_embedding.txt
```

```text
model: text-embedding-3-small
chars: 2854
dimension: 1536
norm: 1.00035
first: 0.00624847412109375
last: 0.0190277099609375
```

**Comentario.** El vector tiene 1536 dimensiones (las de `text-embedding-3-small`) y norma ≈ 1, lo que confirma que los embeddings de OpenAI vienen normalizados; por eso coseno e inner product ordenarían igual. Las componentes individuales no son interpretables por sí solas: lo que importa es que este único punto del espacio representa una conversación de 2.854 caracteres que mezcla cinco necesidades distintas (tienda online, fidelización por puntos, panel de control, pago con tarjeta y emails de confirmación), además de digresiones personales. Es, en la práctica, un "promedio" de todos esos temas, y ese promedio es lo que se compara después con chunks de un solo componente cada uno.

### Paso 2 — Búsqueda semántica (top-5)

```bash
python3 -c "import json;print(json.dumps({'query':open('examples/transcripts/02_ambiguous.txt').read(),'k':5}))" | curl -s -X POST localhost:8000/search -H "Content-Type: application/json" -d @- | python3 -m json.tool
```

```json
{
    "query": "Reunión exploratoria — ... (transcripción completa de 02_ambiguous.txt)",
    "k": 5,
    "search_time_ms": 1004,
    "results": [
        {
            "chunk_id": 16,
            "document_id": 5,
            "chunk_type": "budget_component",
            "content": "[Project: Headless e-commerce storefront with personalized recommendations]\n[Client sector: ecommerce | Year: 2024 | Main tech: node]\n\nComponent: Product catalog API\nDescription: GraphQL catalog API with faceted search, inventory availability and multi-currency pricing backed by Elasticsearch.\nTech stack: node, graphql, elasticsearch\nComplexity: medium\nEstimated hours: 150",
            "distance": 0.6082954696301268,
            "metadata": {
                "year": 2024,
                "chunk_id": "BUD-2024-005::CATALOG-001",
                "budget_id": "BUD-2024-005",
                "complexity": "medium",
                "component_id": "CATALOG-001",
                "client_sector": "ecommerce",
                "estimated_hours": 150,
                "main_technology": "node"
            }
        },
        {
            "chunk_id": 17,
            "document_id": 5,
            "chunk_type": "budget_component",
            "content": "[Project: Headless e-commerce storefront with personalized recommendations]\n[Client sector: ecommerce | Year: 2024 | Main tech: node]\n\nComponent: Cart and checkout service\nDescription: Stateless cart service with promotion engine, tax calculation and a checkout orchestration that integrates the payment provider.\nTech stack: node, redis, postgresql\nComplexity: high\nEstimated hours: 140",
            "distance": 0.6138128095161743,
            "metadata": {
                "year": 2024,
                "chunk_id": "BUD-2024-005::CART-002",
                "budget_id": "BUD-2024-005",
                "complexity": "high",
                "component_id": "CART-002",
                "client_sector": "ecommerce",
                "estimated_hours": 140,
                "main_technology": "node"
            }
        },
        {
            "chunk_id": 18,
            "document_id": 5,
            "chunk_type": "budget_component",
            "content": "[Project: Headless e-commerce storefront with personalized recommendations]\n[Client sector: ecommerce | Year: 2024 | Main tech: node]\n\nComponent: Personalized recommendations\nDescription: Collaborative-filtering recommendations served from a feature store and exposed as a low-latency API for product and cart pages.\nTech stack: node, redis\nComplexity: medium\nEstimated hours: 110",
            "distance": 0.6372392309978392,
            "metadata": {
                "year": 2024,
                "chunk_id": "BUD-2024-005::RECO-003",
                "budget_id": "BUD-2024-005",
                "complexity": "medium",
                "component_id": "RECO-003",
                "client_sector": "ecommerce",
                "estimated_hours": 110,
                "main_technology": "node"
            }
        },
        {
            "chunk_id": 19,
            "document_id": 5,
            "chunk_type": "budget_component",
            "content": "[Project: Headless e-commerce storefront with personalized recommendations]\n[Client sector: ecommerce | Year: 2024 | Main tech: node]\n\nComponent: Storefront PWA\nDescription: Progressive web app storefront consuming the headless APIs with server-side rendering for SEO.\nTech stack: next_js, react\nComplexity: low\nEstimated hours: 60",
            "distance": 0.6387926562842304,
            "metadata": {
                "year": 2024,
                "chunk_id": "BUD-2024-005::STORE-004",
                "budget_id": "BUD-2024-005",
                "complexity": "low",
                "component_id": "STORE-004",
                "client_sector": "ecommerce",
                "estimated_hours": 60,
                "main_technology": "node"
            }
        },
        {
            "chunk_id": 27,
            "document_id": 8,
            "chunk_type": "budget_component",
            "content": "[Project: Fashion returns management and resale portal]\n[Client sector: ecommerce | Year: 2023 | Main tech: dotnet]\n\nComponent: Returns portal\nDescription: Self-service returns portal with label generation, reason capture and automatic restock or resale routing.\nTech stack: dotnet, sqlserver\nComplexity: medium\nEstimated hours: 140",
            "distance": 0.6443924190186967,
            "metadata": {
                "year": 2023,
                "chunk_id": "BUD-2024-008::RET-001",
                "budget_id": "BUD-2024-008",
                "complexity": "medium",
                "component_id": "RET-001",
                "client_sector": "ecommerce",
                "estimated_hours": 140,
                "main_technology": "dotnet"
            }
        }
    ]
}
```

**Comentario.** Los cinco resultados son del sector ecommerce, lo que confirma que el embedding de la transcripción captura el tema general (tienda online). Pero las distancias son altas y muy planas (0,608–0,644, un rango de solo 0,036), claramente peores que las de una query corta y precisa en S08 (~0,41): un único vector para una conversación de cinco minutos que mezcla tienda online, fidelización, panel de control, pagos y emails promedia todos esos temas y no tiene un match dominante. Además, 4 de los 5 chunks pertenecen al mismo presupuesto (BUD-2024-005), así que el top-5 apenas aporta diversidad. `search_time_ms` sube a ~1,5 s, la mayor parte en embeber un texto largo.

### Paso 3 — Lectura de los chunks devueltos

| chunk_id | Presupuesto (proyecto) | Sector | ¿Relevante? |
|---|---|---|---|
| 16 | BUD-2024-005 — Headless e-commerce storefront | ecommerce | Sí, parcialmente: un catálogo de productos con stock es lo que Rubén pide ("que la gente entre, vea los productos y compre"), aunque GraphQL, Elasticsearch y multidivisa están sobredimensionados para una tienda gourmet que de momento solo vende en España. |
| 17 | BUD-2024-005 — Headless e-commerce storefront | ecommerce | Sí, el más relevante: carrito y checkout con pasarela de pago responde a "que pueda pagar con tarjeta… que no se me vayan en el último paso". |
| 18 | BUD-2024-005 — Headless e-commerce storefront | ecommerce | No: Rubén no pide recomendaciones personalizadas. Entra por similitud temática (ecommerce), no por necesidad. |
| 19 | BUD-2024-005 — Headless e-commerce storefront | ecommerce | Parcialmente: una tienda web sí, pero PWA con SSR para SEO no se menciona. |
| 27 | BUD-2024-008 — Fashion returns management and resale portal | ecommerce | No: devoluciones y reventa de moda no aparecen en la transcripción. Además, su metadata tiene `year: 2023` con un `budget_id` de 2024, una inconsistencia en los datos del corpus. |

**Lo que falta.** Ninguno de los cinco chunks cubre tres de las necesidades explícitas del cliente: el programa de puntos o fidelización, el panel de control con pedidos, ventas y stock, y los emails de confirmación de pedido. Con un único vector y top-5, las necesidades minoritarias de la conversación quedan fuera.

---

## 3. Diagnóstico: cinco fallos identificados

> Cinco fallos concretos y verificables que impiden hoy convertir la transcripción en una
> estimación de calidad. Para cada uno: Problema observado / Causa probable / Propuesta de solución.

### Fallo 1 — Un único vector para toda la conversación aplana las distancias
- **Problema observado:** al embeber la transcripción completa de `02_ambiguous.txt` (2.854 caracteres) y buscar, las cinco distancias quedan en 0,608–0,644 (rango de 0,036), sin un match dominante; una query corta y precisa de S08 llegaba a ~0,41.
- **Causa probable:** la transcripción cruda se usa directamente como query; un solo vector promedia cinco necesidades distintas y las digresiones personales del cliente.
- **Propuesta de solución:** una etapa previa que extraiga de la transcripción las necesidades concretas del cliente y genere una query corta por necesidad.

### Fallo 2 — Necesidades explícitas del cliente que no se recuperan
- **Problema observado:** el cliente pide fidelización por puntos, un panel de control con pedidos y stock, y emails de confirmación, pero ninguno de los cinco chunks devueltos cubre esas tres necesidades.
- **Causa probable:** un top-5 sobre un único vector solo recoge el tema dominante (tienda online); las necesidades minoritarias de la conversación quedan fuera del corte.
- **Propuesta de solución:** recuperar por separado para cada necesidad extraída y combinar los resultados, de forma que cada necesidad tenga su propia evidencia.

### Fallo 3 — Un solo presupuesto monopoliza el top-5
- **Problema observado:** 4 de los 5 chunks pertenecen a BUD-2024-005; el chunk 18 (recomendaciones personalizadas) entra aunque el cliente no lo pide.
- **Causa probable:** el ranking es únicamente por distancia; los chunks de un mismo documento comparten la cabecera de proyecto y sector, así que se parecen entre sí y se arrastran unos a otros.
- **Propuesta de solución:** una etapa de selección posterior a la búsqueda que diversifique los resultados entre presupuestos (por ejemplo, limitando chunks por documento).

### Fallo 4 — No hay forma de distinguir un resultado relevante de uno irrelevante
- **Problema observado:** los chunks 18 y 27 (recomendaciones y portal de devoluciones de moda) son irrelevantes y aparecen a 0,637 y 0,644, prácticamente la misma distancia que el chunk 17 (checkout con pago), el más relevante, a 0,614.
- **Causa probable:** `/search` siempre devuelve k resultados y no existe ningún criterio de relevancia más allá de la distancia, que en este corpus separa poco.
- **Propuesta de solución:** una etapa que valore la relevancia de cada chunk respecto a la necesidad concreta y descarte los que no aportan, marcando explícitamente cuándo no hay evidencia histórica.

### Fallo 5 — La recuperación no llega a la estimación
- **Problema observado:** Rails solo invoca `/api/v1/estimate` y `/sessions/{id}/estimate`; ningún cliente llama a `/search`, y el código de estimación no usa la búsqueda vectorial (ver sección 1).
- **Causa probable:** S08 construyó la persistencia y la búsqueda como un camino aislado; la estimación sigue pasando la transcripción directamente al LLM.
- **Propuesta de solución:** una etapa que construya el contexto de la estimación con los chunks seleccionados (componentes, tecnologías y horas históricas) y lo inyecte en el prompt de estimación.

### Otros fallos observados
- La transcripción está en español y el corpus en inglés; no lo hemos medido, pero puede penalizar las distancias.
- Inconsistencia en los datos: el chunk 27 tiene `year: 2023` con un `budget_id` BUD-2024-008.
- La metadata JSONB (`client_sector`, `complexity`, `estimated_hours`) está indexada con GIN pero `/search` no permite filtrar por ella.
- `search_time_ms` sube a ~1,5 s con la transcripción completa, la mayor parte en embeber un texto largo.

---

## 4. Propuesta de evolución arquitectónica

> Segundo diagrama de la misma arquitectura de tres capas, con las cajas/módulos que añadirías para
> cerrar el flujo transcripción → estimación generada. Marca claramente lo NUEVO respecto a la
> sección 1.

```mermaid
flowchart LR
  U((Usuario)) --> WEB
  subgraph L1["Frontend + Backend de negocio — estimator-web (Rails)"]
    WEB["Vistas"] --> SVC["services/estimator_ai/*_client"]
  end
  subgraph L3["Servicio IA — estimator (FastAPI :8000)"]
    EST["POST /api/v1/estimate<br/>POST /sessions/{id}/estimate"]
    NEED["🆕 Extractor de necesidades<br/>(Fallo 1)"]
    MQ["🆕 Recuperación por necesidad<br/>(Fallo 2)"]
    SRCHM["search/<br/>cosine_distance top-k"]
    SEL["🆕 Selector: relevancia + diversidad<br/>(Fallos 3 y 4)"]
    CTX["🆕 Constructor de contexto<br/>(Fallo 5)"]
    GEN["prompts/estimation + critic<br/>(LLM)"]
    EST -->|"transcripción"| NEED
    NEED -->|"lista de necesidades"| MQ
    MQ -->|"una query por necesidad"| SRCHM
    SRCHM -->|"chunks + distance por necesidad"| SEL
    SEL -->|"chunks seleccionados<br/>o 'sin evidencia'"| CTX
    CTX -->|"componentes, tecnologías<br/>y horas históricas"| GEN
    ING["POST /api/v1/ingestion/runs"] --> INGM["ingestion/"]
    EMB["POST /embeddings/ingest"] --> PIPE["embedding_pipeline/"]
  end
  SVC -->|"transcripción"| EST
  GEN -->|"estimación fundamentada"| SVC
  PIPE -->|"chunks + vector(1536)"| PG[("Postgres + pgvector")]
  SRCHM --> PG

  classDef nuevo fill:#d4f7d4,stroke:#2e7d32,stroke-width:2px;
  class NEED,MQ,SEL,CTX nuevo;
```

Las cajas marcadas con 🆕 (en verde) son nuevas respecto al diagrama de la sección 1; el resto ya existe. La flecha `search/ → estimación`, que en la sección 1 terminaba sin consumidor, ahora se cierra a través del selector y del constructor de contexto.

> Párrafo (≤10 líneas): responsabilidad de cada módulo nuevo, qué dato fluye entre ellos, y qué
> pieza es la más crítica — la que atacarías primero si solo pudieras construir una.

**Responsabilidades y flujo.** El *extractor de necesidades* convierte la transcripción en una lista de necesidades concretas del cliente (tienda online, fidelización, panel, pagos, emails), descartando digresiones. La *recuperación por necesidad* lanza una query corta por cada una contra `search/`, para que cada necesidad tenga su propia evidencia. El *selector* descarta chunks irrelevantes, limita los que vienen del mismo presupuesto y marca qué necesidades se quedan sin evidencia histórica. El *constructor de contexto* resume los chunks seleccionados (componente, tecnologías, horas estimadas) y los inyecta en el prompt de estimación existente. Lo que fluye es: transcripción → lista de necesidades → queries → chunks con distancia → chunks seleccionados → contexto → estimación.

**Pieza más crítica.** El constructor de contexto: sin él, por buena que sea la recuperación, la estimación sigue sin ver ningún presupuesto histórico (Fallo 5). Es la única pieza que, por sí sola, ya cambia el resultado final; después atacaría el extractor de necesidades, que es lo que más mejora la calidad de lo recuperado (Fallos 1 y 2).
