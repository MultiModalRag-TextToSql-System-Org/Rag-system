# Mini-RAG System

**Full-Stack RAG Platform · Multimodal Document Intelligence · Text-to-SQL · AI Router · Evaluation · Observability**

Mini-RAG is a full-stack application for asking questions over uploaded documents and connected databases. It supports document ingestion, semantic retrieval, grounded answer generation, knowledge extraction, YouTube ingestion, natural-language SQL, automated evaluation, authentication, and operational monitoring.

> **Documentation scope:** This README describes the application architecture and the development / Docker workflows. Optional integrations such as Qdrant, Ollama, and Langfuse are identified as optional. The exact container names, published ports, volumes, and enabled services are determined by `docker/docker-compose.yml` and its environment files.

---

# 1. System Architecture

## 1.1 Complete Architecture

The diagram below shows how a request moves from the browser through the frontend and FastAPI application, into the controllers and AI providers, and finally to the databases, file storage, and monitoring services.

```mermaid
flowchart TB
    USER([User])

    subgraph CLIENT["1 · CLIENT / PRESENTATION"]
        BROWSER["Web Browser"]
        FE["React 19 Frontend<br/>Vite · TypeScript · Tailwind CSS"]
        UI["Chat · Data · Knowledge · Video<br/>Databases · Evaluation · Projects · Admin<br/>Arabic / English · RTL"]
        BROWSER --> FE --> UI
    end

    subgraph EDGE["2 · HTTP DELIVERY"]
        DEVPROXY["Development: Vite Proxy"]
        NGINX["Production: Nginx Reverse Proxy"]
    end

    subgraph BACKEND["3 · BACKEND APPLICATION · FastAPI / Python 3.11"]
        API["FastAPI Application<br/>Middleware · Dependencies · Validation"]

        subgraph ROUTES["API ROUTES"]
            RA["/api/v1/auth/*"]
            RD["/api/v1/data/*"]
            RN["/api/v1/nlp/*"]
            RK["/api/v1/knowledge/*"]
            RV["/api/v1/video/*"]
            RDB["/api/v1/databases/*"]
            RR["/api/v1/router/*"]
            RS["/sql/*"]
            RH["/api/v1/ · health / version"]
        end

        subgraph CONTROLLERS["CONTROLLERS / APPLICATION ORCHESTRATION"]
            AUTH["Auth System<br/>JWT · OTP · Users · Roles"]
            DATA["DataController<br/>Upload · Validation · Assets"]
            PROCESS["ProcessController<br/>PDF · Image · Excel · TXT"]
            PROJECT["ProjectController<br/>Project Operations"]
            NLP["NLPController<br/>RAG Retrieval · Reranking · Generation"]
            KNOW["KnowledgeController<br/>Summary · Notes · Flashcards · Quiz · FAQ · Q&A"]
            VIDEO["VideoController<br/>YouTube Ingestion"]
            SQL["SQLController<br/>Text-to-SQL · Validation · Execution"]
            EXCELSQL["ExcelSQLController<br/>Excel → SQLite"]
            DBCONN["DatabaseConnectionController<br/>Connection CRUD · Testing"]
            AIROUTER["AIRouterController<br/>Intent: RAG / SQL / Knowledge"]
        end

        API --> RA & RD & RN & RK & RV & RDB & RR & RS & RH
        RA --> AUTH
        RD --> DATA & PROCESS & PROJECT
        RN --> NLP
        RK --> KNOW
        RV --> VIDEO
        RDB --> DBCONN
        RR --> AIROUTER
        RS --> SQL & EXCELSQL
    end

    subgraph AI["4 · AI / PROCESSING PROVIDERS"]
        LLM["LLM Generation<br/>OpenAI · Cohere · HuggingFace<br/>Ollama / OpenAI-compatible API"]
        EMB["Embedding Models<br/>OpenAI · HuggingFace SentenceTransformers"]
        RERANK["Cross-Encoder Reranker<br/>BAAI/bge-reranker-v2-m3"]
        OCR["PaddleOCR<br/>Arabic / English"]
        VLM["Vision-Language Model<br/>Ollama · qwen2.5vl"]
        SQLGUARD["SQLGlot + Query Guardrails<br/>Parse · SELECT-only · Allowlist · LIMIT"]
    end

    subgraph STORAGE["5 · DATABASES / FILE STORAGE"]
        PG[("PostgreSQL + pgvector<br/>Projects · Assets · Chunks · Metadata<br/>Vectors when PGVector is selected")]
        QD[("Qdrant · Optional<br/>Alternative Vector Backend")]
        AUTHDB[("SQLite · auth.db<br/>Users / Authentication State")]
        CONNDB[("SQLite · connections.db<br/>Saved Connection Records")]
        EXCELDB[("SQLite · excel/project_{id}.db<br/>Excel-Generated Tables")]
        SQLDB[("SQLite · sql/{connection}.db<br/>Local / Imported SQL Data")]
        FILES[("Filesystem<br/>assets/files/{project_id}/<br/>Original Uploaded Files")]
        KEY["Fernet Key<br/>.connections.key"]
    end

    subgraph OPS["6 · INFRASTRUCTURE / OBSERVABILITY"]
        DOCKER["Docker Compose<br/>Configured Application Services"]
        PROM["Prometheus<br/>Metrics Collection"]
        GRAF["Grafana<br/>Dashboards"]
        NODE["Node Exporter<br/>Host Metrics"]
        PGEXP["Postgres Exporter<br/>Database Metrics"]
        LANG["Langfuse Cloud · Optional<br/>LLM Tracing"]
        NODE --> PROM
        PGEXP --> PROM
        PROM --> GRAF
    end

    USER --> BROWSER
    UI --> DEVPROXY
    UI --> NGINX
    DEVPROXY --> API
    NGINX --> API

    AUTH --> AUTHDB
    DATA --> FILES & PG
    PROCESS --> FILES & PG
    PROCESS --> OCR & VLM
    PROJECT --> PG

    NLP --> EMB & RERANK & LLM & PG
    NLP -. "when Qdrant is selected" .-> QD
    KNOW --> LLM
    VIDEO --> LLM
    AIROUTER --> NLP & SQL & KNOW
    SQL --> LLM & SQLGUARD & SQLDB
    EXCELSQL --> EXCELDB
    DBCONN --> CONNDB
    CONNDB --> KEY

    API -. "/metrics" .-> PROM
    PG -. "database metrics" .-> PGEXP
    API -. "instrumented LLM calls" .-> LANG

    DOCKER -. "orchestrates configured containers" .-> API
    DOCKER -.-> PG
    DOCKER -.-> PROM
    DOCKER -.-> GRAF
    DOCKER -. "optional" .-> QD
```

### How to read this architecture

1. **The browser** loads the React application. During development, Vite serves the frontend and proxies API calls. In production, Nginx serves the frontend and routes API requests to FastAPI.
2. **FastAPI routes** expose the HTTP API. They delegate work to controllers rather than containing the full application workflow themselves.
3. **Controllers** coordinate application operations such as ingestion, RAG retrieval, SQL execution, knowledge tasks, authentication, and database connection management.
4. **AI providers** isolate model integrations: generation, embeddings, reranking, OCR, and visual understanding.
5. **Persistence** is split by responsibility: PostgreSQL for relational application data, a selected vector backend for semantic search, SQLite for local application/query databases, and the filesystem for original uploads.
6. **Infrastructure services** run through Docker Compose where configured. Prometheus collects metrics, Grafana displays dashboards, and Langfuse traces supported LLM calls.

## 1.2 Component Responsibility Map

| Layer | Main components | Responsibility |
|---|---|---|
| Frontend | React, Vite, TypeScript, Tailwind | UI, user interaction, API communication, Arabic / English interface |
| HTTP delivery | Vite proxy, Nginx | Development proxying and production reverse proxy / static delivery |
| API | FastAPI routes | HTTP endpoints, dependency injection, request validation |
| Controllers | Auth, Data, Process, Project, NLP, Knowledge, Video, SQL, ExcelSQL, DatabaseConnection, AI Router | Application orchestration and business workflows |
| Services | Knowledge and Video services, evaluation modules | Specialized application operations |
| AI providers | LLM, Embedding, Reranker, OCR, VLM | Text generation, vectorization, reranking, text extraction, image understanding |
| SQL layer | SQL providers, SQLGlot, connection store | Schema access, SQL validation, controlled execution, saved connections |
| Relational storage | PostgreSQL | Projects, assets, chunks, and related metadata |
| Vector storage | pgvector or Qdrant | Embedding storage and similarity retrieval |
| Local databases | SQLite | Auth state, connection records, Excel-generated databases, local SQL files |
| File storage | `src/assets/files/` | Original uploaded documents and related runtime files |
| Infrastructure | Docker Compose, Nginx, exporters | Container lifecycle, service networking, deployment |
| Observability | Prometheus, Grafana, Langfuse | Infrastructure metrics, dashboards, LLM traces |

---

# 2. Frontend Architecture

**Main technologies:** React 19, Vite, TypeScript, Tailwind CSS, React Router, TanStack Query.

```mermaid
flowchart TB
    APP["React Application"]
    APP --> AUTH["Authentication"]
    APP --> DASH["Dashboard / Projects"]
    APP --> CHAT["Chat"]
    APP --> DATA["Data Management"]
    APP --> KNOW["Knowledge"]
    APP --> VIDEO["Video"]
    APP --> DB["Database Management"]
    APP --> EVAL["Evaluation"]
    APP --> ADMIN["Settings / Admin Users"]

    AUTH --> AUTH_PAGES["Login · Register · Verify<br/>Forgot Password · Reset Password"]
    CHAT --> CHAT_MODES["RAG · Multimodal<br/>Excel-to-SQL · Database Mode"]
    DATA --> DATA_FLOW["Upload → Process → Index"]
    KNOW --> KNOW_TASKS["Summary · Key Points · Notes<br/>Flashcards · Quiz · FAQ · Mindmap · Q&A"]
    DB --> DB_TASKS["Connection CRUD · Test<br/>Ask SQL · Execute SQL"]
    EVAL --> EVAL_TASKS["RAGAS Dashboard · SQL Dashboard"]
```

| Module | Responsibilities |
|---|---|
| Authentication | Login, registration, email / OTP verification, password recovery |
| Dashboard / Projects | Project navigation and project-level operations |
| Chat | RAG, multimodal, Excel-to-SQL, and database query modes |
| Data | File upload, processing, and vector indexing |
| Knowledge | Summary, key points, notes, flashcards, quiz, FAQ, mindmap, and question answering |
| Video | YouTube ingestion workflows |
| Databases | External connection CRUD, connection testing, natural-language SQL |
| Evaluation | RAGAS and SQL evaluation views |
| Settings / Admin | Application preferences and user administration |
| i18n | Arabic / English translations and RTL support |

**Frontend implementation areas**

- `components/`: reusable layout and UI components.
- `hooks/`: authentication, project, chat, data, knowledge, evaluation, database, and video hooks.
- `lib/api.ts`: API request wrapper and token refresh integration.
- `lib/api-types.ts`: shared frontend API types.
- `pages/app/`: authenticated application pages.
- `pages/auth/`: authentication pages.
- `i18n/`: Arabic and English translations.

---

# 3. Backend Architecture

**Framework:** FastAPI · Python 3.11 · SQLAlchemy 2.x · Alembic.

The backend is organized into distinct responsibilities:

- **Routes** receive HTTP requests and map them to application operations.
- **Controllers** coordinate the main workflows.
- **Services** contain specialized operations used by controllers.
- **Stores** implement provider and persistence integrations.
- **Models / schemas** represent database entities and request / response structures.
- **Helpers** contain shared configuration, file, and SQL utilities.

## 3.1 API Route Map

| Route prefix | Module | Responsibility |
|---|---|---|
| `/api/v1/auth/*` | Auth | Login, registration, verification, refresh, password and account operations |
| `/api/v1/data/*` | Data | Upload, processing, indexing support, and reset operations |
| `/api/v1/nlp/*` | NLP | RAG indexing and answer generation |
| `/api/v1/knowledge/*` | Knowledge | Document-based knowledge tasks |
| `/api/v1/video/*` | Video | YouTube ingestion |
| `/api/v1/databases/*` | Databases | Saved external database connections |
| `/api/v1/router/*` | AI Router | Intent classification and task routing |
| `/sql/*` | SQL | Query generation, execution, ingestion, and evaluation endpoints |
| `/api/v1/` | Health / Version | Application name, version, and basic health response |

> The route prefixes above describe the API groups. For exact endpoint paths, methods, request schemas, and response schemas, use the running FastAPI Swagger page at `/docs`.

## 3.2 Controllers

| Controller | Main responsibility |
|---|---|
| `AIRouterController` | Classifies the user intent and selects RAG, SQL, or Knowledge workflow |
| `NLPController` | Embedding, vector retrieval, metadata filtering, neighbor expansion, reranking, and answer generation |
| `KnowledgeController` | Executes document knowledge tasks using retrieval and an LLM |
| `SQLController` | Retrieves schema, generates SQL, validates it, executes it, and handles controlled retries |
| `ExcelSQLController` | Converts uploaded Excel content into project-scoped SQLite tables and queries them |
| `ProcessController` | Extracts content from PDF, image, Excel, and text inputs, then creates chunks |
| `DataController` | Validates uploads, stores source files, and coordinates asset operations |
| `ProjectController` | Manages project-level operations and directories |
| `VideoController` | Coordinates YouTube ingestion |
| `DatabaseConnectionController` | Tests, saves, lists, and deletes external database connections |
| `BaseController` | Shared controller functionality |

## 3.3 Provider / Store Layer

| Store area | Responsibility |
|---|---|
| `stores/llm/` | Text generation integrations: OpenAI-compatible, Cohere, HuggingFace, and configured local providers |
| `stores/ocr/` | OCR integration, including PaddleOCR |
| `stores/reranker/` | Cross-encoder reranking integration |
| `stores/router/` | Intent definitions and AI routing components |
| `stores/sql/` | SQL providers, validation, schema / execution support, and connection storage |
| `stores/vectordb/` | Vector database abstraction and PGVector / Qdrant implementations |
| `stores/vlm/` | Vision-language model integration, including Ollama |

---

# 4. AI Services

The application separates AI capabilities into providers so model choices can be configured without rewriting the higher-level controllers.

```mermaid
flowchart LR
    CONTROLLERS["Backend Controllers"]
    CONTROLLERS --> GEN["LLM Generation"]
    CONTROLLERS --> EMB["Embeddings"]
    CONTROLLERS --> RERANK["Reranking"]
    CONTROLLERS --> OCR["OCR"]
    CONTROLLERS --> VLM["VLM"]
    CONTROLLERS --> SQLVAL["SQL Validation"]

    GEN --> GENP["OpenAI · Cohere<br/>HuggingFace · Ollama-compatible"]
    EMB --> EMP["OpenAI<br/>HuggingFace Sentence Transformers"]
    RERANK --> RMP["BAAI/bge-reranker-v2-m3"]
    OCR --> OCRP["PaddleOCR · Arabic / English"]
    VLM --> VLMP["Ollama · qwen2.5vl"]
    SQLVAL --> SQLP["SQLGlot + Application Guardrails"]
```

## 4.1 LLM Generation

Used for answer generation, knowledge tasks, SQL generation, intent classification where configured, and other text-generation operations.

Provider selection is controlled by backend configuration. An OpenAI-compatible endpoint can also be used for compatible local inference services.

## 4.2 Embeddings

Transforms text and user questions into vectors for semantic retrieval. The vector dimension configured for the embedding model must match the dimension used by the selected vector collection. Changing the embedding model or dimension requires a compatible collection and re-indexing of the affected documents.

## 4.3 Reranker

A cross-encoder scores candidate passages against the original question and reorders them before final context construction.

Configured model example:

`BAAI/bge-reranker-v2-m3`

## 4.4 OCR and VLM

- **PaddleOCR** extracts text from supported images and scanned document pages, including Arabic and English.
- **VLM** provides visual understanding for image inputs when enabled and configured. The local example used by this project is `qwen2.5vl:3b` through Ollama.

OCR and VLM are complementary: OCR extracts textual content, while a VLM can interpret broader visual content. The actual processing path depends on file type and application configuration.

---

# 5. Document Ingestion and Indexing

## 5.1 Supported Inputs

| Input | Main processing path |
|---|---|
| PDF | PyMuPDF text extraction; OCR / VLM for applicable scanned or visual content |
| Images | OCR and / or VLM |
| Excel | OpenPyXL extraction; Excel-to-SQL workflow when selected |
| TXT | Direct text reading |
| YouTube | Video ingestion service and its configured extraction workflow |

## 5.2 Ingestion Architecture

```mermaid
flowchart TB
    USER["User selects a file"]
    UPLOAD["Frontend Upload"]
    API["POST /api/v1/data/upload/{project_id}"]
    VALIDATE["DataController<br/>Validate upload"]
    FILE["Save original file<br/>assets/files/{project_id}/..."]
    ASSET["Create Asset record"]
    PROCESS["POST /api/v1/data/process/{project_id}"]
    ROUTER["ProcessController<br/>Select extractor"]

    PDF["PDF · PyMuPDF / OCR / VLM"]
    IMG["Image · OCR / VLM"]
    XLS["Excel · OpenPyXL"]
    TXT["TXT · Text extraction"]

    CHUNK["Chunking<br/>chunk size + overlap"]
    META["Attach project / asset / chunk metadata"]
    PERSIST["Persist chunk records<br/>PostgreSQL"]
    INDEX["POST /api/v1/nlp/index/push/{project_id}"]
    EMB["Embedding Provider"]
    VECTOR["Configured Vector DB<br/>PGVector or Qdrant"]

    USER --> UPLOAD --> API --> VALIDATE
    VALIDATE --> FILE --> ASSET --> PROCESS --> ROUTER
    ROUTER --> PDF & IMG & XLS & TXT
    PDF --> CHUNK
    IMG --> CHUNK
    XLS --> CHUNK
    TXT --> CHUNK
    CHUNK --> META --> PERSIST --> INDEX --> EMB --> VECTOR
```

## 5.3 Ingestion Steps

1. The user uploads a file to the project-specific Data API.
2. `DataController` validates the upload and stores the original file.
3. The application creates or updates the corresponding asset record.
4. `ProcessController` selects the relevant extractor according to the file type and configuration.
5. Extracted content is divided into chunks using the configured chunk size and overlap.
6. Chunk metadata is persisted with the relational data.
7. The indexing operation sends chunk text to the embedding provider.
8. Vectors are inserted into the configured vector backend.
9. The indexed content becomes available for retrieval in the relevant project.

---

# 6. RAG Retrieval and Answer Generation

## 6.1 RAG Pipeline

```mermaid
flowchart TB
    QUESTION["User Question"]
    EMB["Embed Query"]
    SEARCH["Vector Similarity Search"]
    FILTER["Project / Asset / File Metadata Filtering"]
    EXPAND["Neighbor Chunk Expansion"]
    MERGE["Merge Consecutive Chunks"]
    RERANK["Cross-Encoder Reranking"]
    CONTEXT["Select Final Contexts"]
    PROMPT["Build Prompt<br/>System Instructions + Context + Question"]
    LLM["LLM Generation"]
    ANSWER["Answer"]
    SOURCES["Source References / Metadata"]

    QUESTION --> EMB --> SEARCH --> FILTER --> EXPAND --> MERGE --> RERANK --> CONTEXT
    CONTEXT --> PROMPT
    QUESTION --> PROMPT
    PROMPT --> LLM --> ANSWER
    CONTEXT --> SOURCES
```

## 6.2 RAG Components

| Stage | Responsibility |
|---|---|
| Query embedding | Converts the user question into a vector |
| Vector search | Retrieves semantically similar chunks |
| Metadata filtering | Restricts retrieval by project and selected asset / file metadata |
| Neighbor expansion | Adds adjacent chunks to preserve surrounding context |
| Chunk merging | Combines consecutive chunks where applicable |
| Reranking | Scores candidate chunks against the question |
| Context selection | Selects the final context passages for the prompt |
| Prompt construction | Combines system instructions, retrieved context, and user question |
| Generation | Produces a response using the configured LLM |
| Sources | Returns source information to support answer inspection |

The retrieval and generation configuration includes settings such as `FINAL_CONTEXTS`, `NEIGHBOR_WINDOW`, `NEIGHBOR_MIN_RERANK`, reranker enablement, and vector search parameters.

---

# 7. SQL and Excel-to-SQL Architecture

## 7.1 Natural Language to SQL

```mermaid
flowchart TB
    QUESTION["Natural Language Question"]
    CONNECTION["Select Database Connection"]
    SCHEMA["Retrieve Accessible Schema"]
    LLM["LLM Generates SQL"]
    PARSE["SQLGlot Parse / Validate"]
    GUARD["Application Guardrails<br/>SELECT-only · Allowlist · LIMIT"]
    EXEC["Read-Only Query Execution"]
    VERIFY["Optional Semantic Verification"]
    RETRY["Controlled Retry / Correction"]
    RESULT["SQL + Result + Execution Metadata"]

    QUESTION --> CONNECTION --> SCHEMA --> LLM --> PARSE --> GUARD --> EXEC
    EXEC --> VERIFY
    VERIFY --> RESULT
    VERIFY -. "when verification or execution indicates a recoverable issue" .-> RETRY
    RETRY --> LLM
```

### SQL workflow

1. Resolve the selected database connection and accessible schema.
2. Ask the configured LLM to generate a query from the user's natural-language question.
3. Parse and validate the generated statement using SQLGlot.
4. Apply application guardrails, including the configured read-only policy and row limits.
5. Execute the query through the configured SQL provider.
6. Optionally perform semantic verification and a controlled retry when enabled.
7. Return the generated SQL and query result to the caller.

### SQL controls

- SELECT-only policy for generated read queries.
- SQL parsing and validation through SQLGlot.
- Configured table / column allowlisting where implemented by the validator.
- Maximum returned row count through `SQL_MAX_ROWS`.
- Configured retry limit through `SQL_MAX_RETRIES`.
- Optional semantic verification through `SQL_SEMANTIC_VERIFY`.
- Connection-level controls and database permissions remain important; application validation is not a replacement for least-privilege database credentials.

## 7.2 Excel-to-SQL

```mermaid
flowchart LR
    FILE["Excel Upload"] --> PARSE["OpenPyXL"]
    PARSE --> TABLES["Create / Load SQLite Tables"]
    TABLES --> SCHEMA["Inspect Table Schema"]
    QUESTION["User Question"] --> GENERATE["LLM SQL Generation"]
    SCHEMA --> GENERATE
    GENERATE --> VALIDATE["SQL Validation"]
    VALIDATE --> EXEC["SQLite Query Execution"]
    EXEC --> RESULT["Query Result"]
```

Excel files can be converted into SQLite tables associated with a project. The project-scoped database is stored using the `excel/project_{id}.db` naming pattern.

---

# 8. AI Router

The AI Router classifies the request intent and delegates the work to the corresponding subsystem.

```mermaid
flowchart TB
    INPUT["User Message"] --> CLASSIFIER["AIRouterController<br/>Intent Classification"]
    CLASSIFIER -->|"RAG / Document Question"| RAG["NLPController"]
    CLASSIFIER -->|"SQL / Database Question"| SQL["SQLController"]
    CLASSIFIER -->|"Knowledge Task"| KNOW["KnowledgeController"]
    RAG --> RESPONSE["Unified Response"]
    SQL --> RESPONSE
    KNOW --> RESPONSE
```

Supported intent groups:

- **RAG:** questions answered from indexed project documents.
- **SQL:** questions requiring structured database queries.
- **Knowledge:** document-based tasks such as summaries, notes, flashcards, quizzes, FAQ, mindmaps, and question answering.

The router selects a workflow; the destination controller remains responsible for executing that workflow.

---

# 9. Database and Storage Architecture

The system uses separate persistence mechanisms for relational records, vectors, authentication, saved connections, query databases, and uploaded files.

## 9.1 Storage Architecture

```mermaid
flowchart TB
    APP["FastAPI Application"]

    APP --> PG["PostgreSQL + pgvector"]
    APP --> VDB["Vector Backend Selection"]
    APP --> AUTHDB["SQLite · auth.db"]
    APP --> CONNDB["SQLite · connections.db"]
    APP --> EXCELDB["SQLite · excel/project_{id}.db"]
    APP --> SQLDB["SQLite · sql/{connection}.db"]
    APP --> FILES["Filesystem · assets/files/{project_id}/"]

    VDB --> PGV["PGVector · default configuration"]
    VDB --> QD["Qdrant · optional alternative"]
    CONNDB -. "encrypted connection secrets" .-> KEY["Fernet key · .connections.key"]
```

## 9.2 PostgreSQL

PostgreSQL is the primary relational database for application data managed through the SQLAlchemy models and Alembic migrations.

The project data model includes entities such as:

- Projects.
- Assets / uploaded file records.
- Document chunks and their metadata.
- Vector-related records when the PGVector backend is selected.

The database name is configured through `POSTGRES_MAIN_DATABASE`.

## 9.3 Vector Database

The vector backend is selected through `VECTOR_DB_BACKEND`.

| Backend | Role |
|---|---|
| `PGVECTOR` | Default configuration; stores vectors in PostgreSQL using pgvector |
| `QDRANT` | Optional alternative vector database backend |

The embedding model and vector dimension must be consistent between indexing and retrieval. Replacing the embedding model or dimension generally requires rebuilding the corresponding vector collection and re-indexing documents.

## 9.4 SQLite Databases

| File / pattern | Responsibility |
|---|---|
| `assets/database/auth.db` | Authentication records and related auth state |
| `assets/database/connections.db` | Saved external database connection records |
| `assets/database/excel/project_{id}.db` | Project-specific Excel-generated tables |
| `assets/database/sql/{connection}.db` | Local / imported SQL database files |

## 9.5 Uploaded Files and Secrets

```text
src/assets/
├── files/
│   └── {project_id}/                 # Original uploaded files
└── database/
    ├── auth.db                       # Authentication database
    ├── connections.db                # Saved connection records
    ├── .connections.key              # Fernet encryption key
    ├── excel/
    │   └── project_{id}.db           # Excel-generated SQLite database
    └── sql/
        └── {connection}.db           # Local / imported SQL database
```

The Fernet key is security-sensitive. Back it up securely and do not commit it to Git. Losing the key may make previously encrypted connection secrets unreadable.

---

# 10. Authentication and Authorization

Authentication is implemented as a dedicated subsystem and is separate from the RAG retrieval pipeline.

## 10.1 Authentication Architecture

```mermaid
flowchart TB
    USER["User"] --> FE["React Authentication UI"]
    FE --> ROUTE["Auth API Routes"]
    ROUTE --> DEP["Dependencies / Auth Service"]
    DEP --> SECURITY["Security Functions<br/>Argon2id · JWT · OTP · HMAC"]
    DEP --> STORE["Auth Store"]
    STORE --> DB[("SQLite · auth.db")]
    DEP --> ACCESS["Access Token"]
    DEP --> REFRESH["Refresh Token"]
    ACCESS --> PROTECTED["Protected API Routes"]
    PROTECTED --> RBAC["Role / Permission Checks"]
```

## 10.2 Authentication Features

| Feature | Configured behavior / implementation |
|---|---|
| Access token | JWT signed with HS256 |
| Access lifetime | 15 minutes in the documented configuration |
| Refresh token | Rotating refresh token; documented lifetime is 14 days |
| Access token storage | In-memory on the frontend |
| Refresh token storage | Frontend local storage in the documented implementation; stored token state is hashed in the database |
| Refresh rotation | Refresh creates a new access token and refresh token; the previous refresh token is revoked |
| Reuse detection | Reuse of a revoked refresh token can revoke the associated token family |
| Password hashing | Argon2id |
| OTP | Six digits; HMAC-based hashing; 10-minute TTL and limited attempts in the documented configuration |
| Rate limiting | IP-based; documented default is 30 requests per minute |
| Account lockout | Documented default: temporary 15-minute lock after five failed logins |
| Roles | `user`, `admin` |
| Token version | Changing password or role increments the token version to invalidate existing access tokens |

Actual values should be checked against `src/auth/config.py` and the active environment configuration before deployment.

## 10.3 Login and Token Refresh Sequence

```mermaid
sequenceDiagram
    actor User
    participant UI as React Frontend
    participant API as FastAPI Auth Routes
    participant SVC as Auth Service
    participant DB as auth.db

    User->>UI: Submit credentials
    UI->>API: Login request
    API->>SVC: Authenticate user
    SVC->>DB: Load user / auth state
    DB-->>SVC: User record
    SVC->>SVC: Verify password with Argon2id
    SVC-->>UI: Access token + refresh token

    UI->>API: Request protected resource
    API->>SVC: Validate access token and permissions
    SVC-->>API: Authenticated / authorized
    API-->>UI: Protected response

    UI->>API: Refresh request
    API->>SVC: Validate and rotate refresh token
    SVC->>DB: Revoke old token / persist new token state
    DB-->>SVC: Updated state
    SVC-->>UI: New access token + refresh token
```

## 10.4 Connection Secret Encryption

Saved external database connection credentials are encrypted using Fernet. The connection records are stored in `connections.db`; the encryption key is stored separately at the configured key path (documented default: `assets/database/.connections.key`).

Do not commit the key or expose it through logs, API responses, or frontend code.

---

# 11. Docker and Production Infrastructure

Docker Compose is used to run the configured production services and supporting infrastructure. The exact service set is defined by `docker/docker-compose.yml`.

## 11.1 Deployment Architecture

```mermaid
flowchart TB
    BROWSER["Browser"]
    subgraph COMPOSE["Docker Compose Environment"]
        NGINX["Nginx<br/>Static Frontend + Reverse Proxy"]
        API["FastAPI Backend Container"]
        PG[("PostgreSQL + pgvector Container")]
        QD[("Qdrant · optional")]
        OLLAMA["Ollama · optional"]
        PROM["Prometheus"]
        GRAF["Grafana"]
        NODE["Node Exporter"]
        PGEXP["Postgres Exporter"]
        NGINX --> API
        API --> PG
        API -. "when enabled" .-> QD
        API -. "when enabled" .-> OLLAMA
        API --> PROM
        NODE --> PROM
        PGEXP --> PROM
        PROM --> GRAF
    end
    LANG["Langfuse Cloud · external"]
    BROWSER --> NGINX
    API -. "LLM traces" .-> LANG
```

## 11.2 Infrastructure Services

| Service / component | Technology | Responsibility |
|---|---|---|
| Frontend delivery | Nginx + built React assets | Serves static frontend files and routes API traffic in production |
| Backend | FastAPI | Application APIs and business workflows |
| Relational database | PostgreSQL + pgvector (version defined by the Compose image) | Relational application storage and, when selected, vector storage |
| Alternative vector DB | Qdrant | Optional vector storage backend |
| Local inference | Ollama | Optional local LLM / VLM inference |
| Metrics collection | Prometheus | Scrapes configured application and infrastructure metrics |
| Dashboards | Grafana | Displays Prometheus metrics |
| Host exporter | Node Exporter | Exposes host-level metrics |
| Database exporter | Postgres Exporter | Exposes PostgreSQL metrics |
| LLM observability | Langfuse Cloud | External LLM tracing service |

**Important distinction:** Langfuse Cloud is external. Qdrant and Ollama are optional. A service is only running when it is defined and enabled in the active Compose configuration.

## 11.3 Docker Directory

```text
docker/
├── docker-compose.yml
├── env/
│   ├── .env.app
│   ├── .env.postgres
│   ├── .env.grafana
│   └── .env.postgres-exporter
├── nginx/
│   └── default.conf
├── prometheus/
│   └── prometheus.yml
└── rag/
    ├── Dockerfile
    ├── entrypoint.sh
    └── alembic.ini
```

## 11.4 Docker Networking and Ports

Inside the Compose network, containers should communicate using their **Compose service names** and container ports. For PostgreSQL, the usual container port is `5432`.

When the backend runs directly on the host, it must connect through the PostgreSQL **published host port** configured in `docker-compose.yml`. Do not assume the host port is the same as the container port; inspect the `ports:` mapping.

Useful inspection commands:

```bash
# Show the services defined by Compose
docker compose -f docker/docker-compose.yml config --services

# Show the resolved Compose configuration (review before sharing; it may contain secrets)
docker compose -f docker/docker-compose.yml config

# Show running containers and published ports
docker compose -f docker/docker-compose.yml ps
```

---

# 12. Observability and Monitoring

```mermaid
flowchart LR
    API["FastAPI"] -->|"/metrics"| PROM["Prometheus"]
    NODE["Node Exporter"] --> PROM
    PGEXP["Postgres Exporter"] --> PROM
    PROM --> GRAF["Grafana Dashboards"]
    API -. "instrumented LLM operations" .-> LANG["Langfuse Cloud"]
```

## 12.1 Prometheus

Prometheus collects metrics from the targets configured in `docker/prometheus/prometheus.yml`, such as:

- FastAPI metrics, when the metrics endpoint is enabled.
- PostgreSQL metrics through Postgres Exporter.
- Host metrics through Node Exporter.

## 12.2 Grafana

Grafana visualizes metrics collected by Prometheus. Dashboard availability and data sources depend on the provisioning and environment configuration.

## 12.3 Langfuse

Langfuse provides traces for supported LLM calls. Configure the public key, secret key, and base URL in the backend environment. Do not publish Langfuse credentials.

---

# 13. Evaluation

The project contains separate evaluation workflows for retrieval-augmented generation and SQL execution.

```mermaid
flowchart TB
    EVAL["Evaluation Framework"]
    EVAL --> RAGAS["RAGAS Evaluator"]
    EVAL --> SQLEVAL["SQL Evaluator"]

    RAGAS --> RAGDATA["RAG Golden Dataset"]
    RAGAS --> JUDGE["Configured LLM Judge"]
    RAGAS --> RAGMETRICS["Faithfulness<br/>Context Precision<br/>Context Recall"]

    SQLEVAL --> SQLDATA["SQL Golden Dataset"]
    SQLEVAL --> EXEC["Execute Generated SQL"]
    EXEC --> ACC["Execution Accuracy<br/>Result-set comparison"]

    RAGMETRICS --> REPORT["CSV Evaluation Reports"]
    ACC --> REPORT
```

## 13.1 Datasets

| Dataset | Intended evaluation |
|---|---|
| `rag_egyptian_civil_code_60.json` | Arabic legal-document RAG questions |
| `sql_excel_test_60.json` | SQL over Excel-generated SQLite data |
| `sql_sakila_60.json` | SQL over a connected relational database |

Dataset files are located under `src/evaluation/datasets/`.

## 13.2 RAGAS Metrics

| Metric | What it assesses |
|---|---|
| Faithfulness | Whether the generated answer is supported by the retrieved context |
| Context Precision | Whether retrieved context is relevant to the question / reference |
| Context Recall | Whether the retrieved context covers the information needed by the reference answer |

## 13.3 SQL Evaluation

The SQL evaluator executes generated queries and compares their result sets with expected results. The main metric is **execution accuracy**, based on result-set equality under the evaluator's comparison rules.

## 13.4 Run RAG Evaluation

Run from the repository root (the commands enter `src/`):

```bash
cd src

PYTHONPATH=. python evaluation/ragas_evaluator.py \
  --json evaluation/datasets/rag_egyptian_civil_code_60.json \
  --file-id "<asset_name>" \
  --tag civil_code
```

The `--file-id` value must identify the indexed asset expected by the evaluator. In the documented schema, the asset identifier is obtained from the `assets` table. For example, inspect the latest file asset with:

```bash
docker compose -f ../docker/docker-compose.yml exec pgvector \
  psql -U postgres -d ragsystem \
  -c "SELECT asset_name FROM assets WHERE asset_type='file' ORDER BY created_at DESC LIMIT 1;"
```

Adjust the Compose service name, database name, and PostgreSQL username if they differ in your environment.

## 13.5 Run SQL Evaluation

Run from `src/` (start from the repository root):

```bash
cd src
```

**Excel mode:**

```bash
PYTHONPATH=. python evaluation/sql_evaluator.py \
  --questions evaluation/datasets/sql_excel_test_60.json \
  --mode excel \
  --tag excel
```

**Connected database mode:**

```bash
PYTHONPATH=. python evaluation/sql_evaluator.py \
  --questions evaluation/datasets/sql_sakila_60.json \
  --mode database \
  --db "conn://<connection_id>" \
  --tag sakila
```

Evaluation CSV files are written under:

```text
src/evaluation/results/
```

Evaluation result files are runtime outputs and should not be committed unless intentionally publishing selected evaluation artifacts.

---

# 14. Repository Structure

```text
Rag-system/
│
├── src/                              # FastAPI backend
│   ├── auth/                         # Authentication subsystem
│   │   ├── config.py
│   │   ├── dependencies.py
│   │   ├── errors.py
│   │   ├── ratelimit.py
│   │   ├── routes.py
│   │   ├── schemas.py
│   │   ├── security.py
│   │   ├── senders.py
│   │   ├── service.py
│   │   └── store.py
│   │
│   ├── controllers/                  # Application orchestration
│   │   ├── AIRouterController.py
│   │   ├── BaseController.py
│   │   ├── DatabaseConnectionController.py
│   │   ├── DataController.py
│   │   ├── ExcelSQLController.py
│   │   ├── KnowledgeController.py
│   │   ├── NLPController.py
│   │   ├── ProcessController.py
│   │   ├── ProjectController.py
│   │   ├── SQLController.py
│   │   └── VideoController.py
│   │
│   ├── helpers/                      # Shared helpers
│   │   ├── config.py
│   │   ├── file_utils.py
│   │   └── sql_access.py
│   │
│   ├── models/                       # ORM models and database schemas
│   │   ├── AssetModel.py
│   │   ├── ChunkModel.py
│   │   ├── ProjectModel.py
│   │   ├── SQLModel.py
│   │   ├── VideoModel.py
│   │   └── db_schemes/
│   │       └── ragsystem/             # Alembic configuration / migrations
│   │
│   ├── routes/                       # FastAPI route modules
│   │   ├── base.py
│   │   ├── data.py
│   │   ├── databases.py
│   │   ├── knowledge.py
│   │   ├── nlp.py
│   │   ├── router.py
│   │   ├── sql.py
│   │   ├── video.py
│   │   └── schemes/
│   │
│   ├── services/                     # Domain services
│   │   ├── knowledge/
│   │   └── video/
│   │
│   ├── stores/                       # Provider and persistence adapters
│   │   ├── llm/
│   │   ├── ocr/
│   │   ├── reranker/
│   │   ├── router/
│   │   ├── sql/
│   │   ├── vectordb/
│   │   └── vlm/
│   │
│   ├── evaluation/
│   │   ├── datasets/
│   │   │   ├── rag_egyptian_civil_code_60.json
│   │   │   ├── sql_excel_test_60.json
│   │   │   └── sql_sakila_60.json
│   │   ├── results/                  # Generated reports; normally gitignored
│   │   ├── ragas_evaluator.py
│   │   └── sql_evaluator.py
│   │
│   ├── assets/                       # Runtime files and local databases
│   │   ├── files/{project_id}/
│   │   └── database/
│   │       ├── auth.db
│   │       ├── connections.db
│   │       ├── .connections.key
│   │       ├── excel/
│   │       └── sql/
│   │
│   ├── main.py
│   ├── requirements.txt
│   └── .env                          # Local backend configuration; do not commit
│
├── frontend/                         # React frontend
│   ├── src/
│   │   ├── components/
│   │   │   ├── layout/
│   │   │   └── ui/
│   │   ├── hooks/
│   │   ├── i18n/
│   │   ├── lib/
│   │   ├── pages/
│   │   │   ├── app/
│   │   │   └── auth/
│   │   ├── App.tsx
│   │   ├── main.tsx
│   │   └── index.css
│   ├── package.json
│   ├── vite.config.ts
│   ├── tailwind.config.js
│   ├── tsconfig.json
│   └── nginx.conf
│
├── docker/                           # Container and monitoring configuration
│   ├── docker-compose.yml
│   ├── env/
│   ├── nginx/
│   ├── prometheus/
│   └── rag/
│
└── README.md
```

---

# 15. Local Development Setup

This section runs PostgreSQL in Docker while running the FastAPI backend and React frontend directly on the host.

## 15.1 Prerequisites

| Tool | Version / requirement | Check |
|---|---|---|
| Python | 3.11+ | `python --version` |
| Conda | Recommended | `conda --version` |
| Node.js | 20.19+ or 22+ | `node -v` |
| npm | Installed with Node.js | `npm -v` |
| Docker Engine | Supported Docker Engine | `docker --version` |
| Docker Compose | Compose plugin | `docker compose version` |
| PostgreSQL | Version matching the configured pgvector image, normally via Compose | `docker compose ps` |
| Ollama | Optional, for local inference | `ollama --version` |

## 15.2 Clone the Repository

```bash
git clone <repository-url>
cd <directory-created-by-git-clone>
```

The commands below are relative to the repository root. Open each new terminal in that directory before running a command that starts with `cd src`, `cd frontend`, or `cd docker`.

The expected layout is:

```text
repository-root/
├── src/
├── frontend/
└── docker/
```

## 15.3 Create the Python Environment

```bash
cd src

conda create -n mini-rag-app python=3.11 -y
conda activate mini-rag-app

python -m pip install --upgrade pip
pip install -r requirements.txt
```

When the environment already exists, activate it rather than creating it again:

```bash
conda activate mini-rag-app
```

## 15.4 Configure the Backend Environment

Create `src/.env` and configure it for local development. Do not commit this file.

```bash
cd src
touch .env
nano .env
```

### Backend `.env` template

Replace placeholders with real credentials and values matching your local Compose configuration.

```dotenv
# Application
APP_NAME=mini-RAG
APP_VERSION=0.1

# PostgreSQL
POSTGRES_USERNAME=postgres
POSTGRES_PASSWORD=CHANGE_ME
POSTGRES_HOST=127.0.0.1
# Use the HOST port published by docker-compose.yml.
# If Compose maps 5000:5432, use 5000 here.
# If Compose maps 5432:5432, use 5432 here.
POSTGRES_PORT=5000
POSTGRES_MAIN_DATABASE=ragsystem

# LLM generation - choose a provider supported by the application
GENERATION_BACKEND=OPENAI
GENERATION_MODEL_ID=gpt-4o-mini
OPENAI_API_KEY=YOUR_API_KEY
OPENAI_API_URL=

# Embeddings - model dimension must match the vector collection
EMBEDDING_BACKEND=OPENAI
EMBEDDING_MODEL_ID=text-embedding-3-small
EMBEDDING_MODEL_SIZE=1536

# Vector database
VECTOR_DB_BACKEND=PGVECTOR
VECTOR_DB_DISTANCE_METHOD=cosine
VECTOR_DB_PGVEC_INDEX_THRESHLOD=300

# Reranker
RERANKER_PROVIDER=huggingface
RERANKER_MODEL_ID=BAAI/bge-reranker-v2-m3
RERANK_ENABLED=true
FINAL_CONTEXTS=5
NEIGHBOR_WINDOW=1
NEIGHBOR_MIN_RERANK=0.5

# SQL
SQL_PROVIDER=sqlite
SQL_DATABASE_URL=sqlite:///assets/database/sql/ecommerce.db
SQL_MAX_ROWS=100
SQL_MAX_RETRIES=2

# Authentication
AUTH_ENABLED=true
AUTH_DATABASE_URL=sqlite:///assets/database/auth.db
JWT_SECRET_KEY=REPLACE_WITH_A_RANDOM_SECRET
AUTH_ADMIN_IDENTIFIERS=admin@example.com
AUTH_EMAIL_DELIVERY=console

# External database connections
CONNECTIONS_DB_PATH=assets/database/connections.db
CONNECTIONS_SECRET_KEY=REPLACE_WITH_A_FERNET_KEY
CONNECTIONS_ALLOW_PRIVATE_HOSTS=true
SQLITE_CONNECT_DIR=assets/database/sql

# Langfuse - optional
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

**PostgreSQL port note:** `POSTGRES_PORT` above is an example for a Compose mapping of `5000:5432`. Inspect `docker-compose.yml` and use the actual host-side port. The backend container must instead use the PostgreSQL Compose service name and internal port `5432`.

### Generate secrets

Generate a JWT secret:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Generate a Fernet key:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Place the generated values in `.env`. Keep the Fernet key stable: do not regenerate it after encrypting connection credentials unless you intentionally migrate those credentials.

## 15.5 Start PostgreSQL + pgvector

From the repository root:

```bash
cd docker
docker compose up -d pgvector
docker compose ps
```

If the Compose service has a different name, list the configured service names:

```bash
docker compose config --services
```

Check PostgreSQL readiness (replace the host port if needed):

```bash
pg_isready -h 127.0.0.1 -p 5432 -U postgres
```

## 15.6 Run Database Migrations

The backend schema is managed through Alembic migrations.

```bash
cd src/models/db_schemes/ragsystem
alembic upgrade head
```

Run migrations after configuring the backend environment and confirming that PostgreSQL is reachable.

## 15.7 Start the Backend

From `src/`:

```bash
cd src
conda activate mini-rag-app
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Backend base URL:

`http://localhost:8000`

Swagger documentation:

`http://localhost:8000/docs`

Basic application endpoint:

```bash
curl http://localhost:8000/api/v1/
```

The response should contain the configured application name and version if the application starts successfully.

## 15.8 Start the Frontend

Open another terminal:

```bash
cd frontend
npm install
```

Configure the frontend backend URL if required by the frontend API client and Vite configuration:

```bash
printf '%s\n' 'VITE_BACKEND_URL=http://localhost:8000' > .env.local
```

Start Vite:

```bash
npm run dev
```

Frontend development URL:

`http://localhost:5173`

> Confirm that `frontend/vite.config.ts` and `frontend/src/lib/api.ts` both target `http://localhost:8000`, or use the same Vite proxy configuration. Avoid mismatched backend URLs between the API client and the development proxy.

---

# 16. Ollama Setup (Optional)

Ollama can provide local model inference when the configured LLM or VLM provider uses it.

## 16.1 Start Ollama

```bash
ollama serve
```

In another terminal, pull the model required by the configured provider:

```bash
ollama pull qwen2.5vl:3b
```

The project has also used local Qwen text-generation models. Pull the exact model name configured in the application rather than assuming that every model tag is installed.

## 16.2 OpenAI-Compatible Local Text Generation

Example backend configuration for a local Ollama model:

```dotenv
GENERATION_BACKEND=OPENAI
GENERATION_MODEL_ID=qwen2.5:7b-instruct
OPENAI_API_KEY=ollama
OPENAI_API_URL=http://127.0.0.1:11434/v1/
```

The backend's provider configuration must use an OpenAI-compatible client for this setup. The VLM configuration is separate and should point to the configured Ollama model for image understanding.

**Docker note:** `127.0.0.1` inside a backend container refers to that container, not the host machine. When the backend runs in Docker, configure an Ollama endpoint reachable from the Compose network or host, and use the correct service / host address for that deployment.

---

# 17. Production Setup with Docker Compose

The production workflow builds the frontend and packages the application according to the configured Dockerfile and Compose services.

## 17.1 Configure Docker Environment Files

Review the following files before starting:

```text
docker/env/.env.app
docker/env/.env.postgres
docker/env/.env.grafana
docker/env/.env.postgres-exporter
```

Use strong, unique credentials. Do not reuse example passwords or commit populated environment files.

For a backend container connecting to PostgreSQL on the same Compose network, the usual configuration is:

```dotenv
POSTGRES_HOST=pgvector
POSTGRES_PORT=5432
```

The host value must match the PostgreSQL service name in `docker-compose.yml`.

Configure the LLM endpoint according to the selected provider. For Ollama running as a Compose service, the URL normally uses the Compose service name, for example:

```dotenv
OPENAI_API_URL=http://ollama:11434/v1/
```

Use this only if the Compose file actually defines an `ollama` service and the backend shares a network with it.

## 17.2 Build the Frontend

```bash
cd frontend
npm install
npm run build
```

The build output is normally generated under `frontend/dist/`. The Docker build configuration is responsible for copying or serving these assets in the production image, according to the repository's Dockerfile.

## 17.3 Build and Start the Stack

```bash
cd docker
docker compose up -d --build
```

Inspect service status:

```bash
docker compose ps
```

Follow logs:

```bash
docker compose logs -f
```

Follow one service only:

```bash
docker compose logs -f <service-name>
```

## 17.4 Stop the Stack

Stop containers and keep persistent volumes:

```bash
docker compose down
```

Stop containers and remove persistent volumes:

```bash
docker compose down -v
```

> **Warning:** `docker compose down -v` can permanently delete PostgreSQL and other volume-backed data. Use it only when data removal is intentional.

## 17.5 Common Service URLs

The exact URLs depend on published ports in `docker-compose.yml`.

| Service | Typical local URL |
|---|---|
| Frontend through Nginx | `http://localhost` |
| Backend Swagger, if published | `http://localhost:<backend-port>/docs` |
| Ollama, if published | `http://localhost:11434` |
| Prometheus, if published | `http://localhost:9090` |
| Grafana, if published | `http://localhost:3000` |
| Qdrant dashboard, if enabled and published | `http://localhost:6333/dashboard` |

Do not assume a URL is active until the corresponding service is enabled and its port is published in Compose.

---

# 18. Environment Variable Reference

The following groups describe the variables used by the documented configuration. The application's config implementation is the source of truth for optionality, defaults, and exact accepted values.

| Category | Variables |
|---|---|
| Application | `APP_NAME`, `APP_VERSION` |
| PostgreSQL | `POSTGRES_USERNAME`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_MAIN_DATABASE` |
| Generation | `GENERATION_BACKEND`, `GENERATION_MODEL_ID`, `OPENAI_API_URL`, `OPENAI_API_KEY` |
| Embeddings | `EMBEDDING_BACKEND`, `EMBEDDING_MODEL_ID`, `EMBEDDING_MODEL_SIZE` |
| Vector DB | `VECTOR_DB_BACKEND`, `VECTOR_DB_DISTANCE_METHOD`, `VECTOR_DB_PGVEC_INDEX_THRESHLOD` |
| Reranker | `RERANKER_PROVIDER`, `RERANKER_MODEL_ID`, `RERANK_ENABLED` |
| Retrieval | `FINAL_CONTEXTS`, `NEIGHBOR_WINDOW`, `NEIGHBOR_MIN_RERANK` |
| SQL | `SQL_PROVIDER`, `SQL_DATABASE_URL`, `SQL_MAX_ROWS`, `SQL_MAX_RETRIES` |
| SQL verification | `SQL_SEMANTIC_VERIFY`, `SQL_SCHEMA_CACHE_TTL` |
| Auth | `AUTH_ENABLED`, `AUTH_DATABASE_URL`, `JWT_SECRET_KEY`, `AUTH_ADMIN_IDENTIFIERS`, `AUTH_DEFAULT_REGION` |
| Email | `AUTH_EMAIL_DELIVERY`, `SMTP_*` |
| SMS | `AUTH_SMS_DELIVERY`, `TWILIO_*` |
| Connections | `CONNECTIONS_DB_PATH`, `CONNECTIONS_SECRET_KEY`, `CONNECTIONS_ALLOW_PRIVATE_HOSTS`, `CONNECTIONS_MAX_PER_PROJECT` |
| SQLite connections | `SQLITE_CONNECT_DIR`, `SQLITE_UPLOAD_MAX_MB` |
| Observability | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` |
| Internationalization | `PRIMARY_LANG`, `DEFAULT_LANG` |

> `VECTOR_DB_PGVEC_INDEX_THRESHLOD` is written exactly as it appears in the supplied project configuration. Do not rename it without checking the corresponding settings definition and all references in the code.

---

# 19. Security and Operational Notes

- Never commit `.env`, Docker environment files containing secrets, JWT secrets, API keys, database passwords, SMTP / Twilio credentials, Langfuse secrets, or `.connections.key`.
- Use a dedicated PostgreSQL user with only the permissions the application requires. Avoid using a superuser account in production.
- Keep generated SQL read-only at both the application and database-permission layers. SQL validation is an additional control, not a substitute for database privileges.
- Restrict access to the database connection-management endpoints and enforce project / user authorization before using a saved connection.
- Treat `CONNECTIONS_ALLOW_PRIVATE_HOSTS=true` carefully. Allowing private network destinations can be necessary for trusted internal database connections, but it also increases the impact of an abused connection feature. Use network egress restrictions and strict authorization in production.
- Do not expose Ollama, PostgreSQL, Qdrant, Prometheus, or Grafana publicly unless access controls and network restrictions are configured.
- Bind development servers to `0.0.0.0` only when access from other devices or containers is required. Production exposure should be controlled by the reverse proxy and firewall.
- Persist database volumes and back up uploaded files, database files, and the Fernet key according to a recovery plan.
- Protect uploaded files and enforce upload size, type, and access controls.
- Avoid logging access tokens, refresh tokens, passwords, API keys, connection strings, or decrypted database credentials.
- Run migrations deliberately and back up the database before schema changes in production.

---

# 20. Troubleshooting

| Symptom | Likely cause | What to check |
|---|---|---|
| Backend cannot connect to PostgreSQL | Incorrect host or port | Host process uses the published host port; container process uses the Compose service name and port `5432` |
| `relation does not exist` | Migrations have not been applied to the target database | Confirm database name, then run `alembic upgrade head` |
| `pg_isready` fails | PostgreSQL is not ready or credentials / host port are wrong | Check `docker compose ps`, logs, username, and published port |
| Embedding dimension mismatch | Existing collection dimension differs from configured embedding model | Align embedding model and dimension; recreate / re-index the collection when required |
| Empty or invalid OpenAI base URL | Provider receives an empty base URL or configuration parses it unexpectedly | Check settings parsing and ensure the provider only passes a base URL when configured |
| Local Ollama connection fails | Ollama is not running or the URL is wrong from the backend's network namespace | Start `ollama serve`; test the endpoint from the same host / container where FastAPI runs |
| VLM request fails | Model is missing, endpoint is unreachable, or image settings exceed local limits | Check `ollama list`, model name, endpoint, image size, and application VLM configuration |
| RAG retrieves no relevant chunks | Asset not processed / indexed, wrong project or file filter, or model mismatch | Confirm processing and indexing completed; inspect asset metadata and vector collection configuration |
| SQL returns no rows | Wrong database connection, schema mismatch, or incorrect generated query | Check selected connection, schema access, generated SQL, and database contents |
| Auth token rejected | Expired token, refresh rotation, token version change, or incorrect JWT secret | Check system clock, auth configuration, token refresh flow, and backend logs without logging token values |
| Langfuse traces missing | Keys / base URL are incorrect or the relevant provider call is not instrumented | Check environment loading, credentials, network access, and provider instrumentation |
| Frontend calls the wrong backend port | Stale `VITE_BACKEND_URL`, API base URL, or Vite proxy target | Check `frontend/.env*`, `vite.config.ts`, and `frontend/src/lib/api.ts` together |

Useful diagnostics:

```bash
# Container state and published ports
docker compose -f docker/docker-compose.yml ps

# Service logs
docker compose -f docker/docker-compose.yml logs --tail=200

# Memory and swap
free -h

# Disk space
df -h

# Ollama installed models (server must be running for `ollama ps`)
ollama list
ollama ps
```

---

# 21. Development Workflow

A typical local workflow uses separate terminals:

**Terminal 1 — PostgreSQL:**

```bash
cd docker
docker compose up -d pgvector
```

**Terminal 2 — Ollama (only when using local models):**

```bash
ollama serve
```

**Terminal 3 — Backend:**

```bash
cd src
conda activate mini-rag-app
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

**Terminal 4 — Frontend:**

```bash
cd frontend
npm run dev
```

**Useful development checks:**

```bash
# Backend API / Swagger
curl http://localhost:8000/api/v1/

# Frontend build check
cd frontend
npm run build

# Compose configuration validation
cd docker
docker compose config --quiet
```

---

# 22. License

Internal project. All rights reserved.

---

# 23. AWS Production Architecture

The production deployment is designed around AWS-managed infrastructure and containerized application services. The architecture separates HTTP request handling, asynchronous processing, relational storage, file storage, and monitoring.

## 23.1 AWS Architecture

```mermaid
flowchart TB
    USER["Users / Browser"]
    CDN["CloudFront CDN"]
    ALB["Application Load Balancer"]

    subgraph AWS["AWS Cloud · eu-north-1"]
        ECR["Amazon ECR<br/>Backend / Frontend Images"]

        subgraph ECS["Amazon ECS · Fargate"]
            FE["Frontend Service<br/>Nginx"]
            BE["Backend Service<br/>FastAPI"]
            WORKER["Celery Worker Service"]
        end

        MQ["RabbitMQ<br/>Celery Message Broker"]
        REDIS["Redis<br/>Optional Cache / Result Backend"]

        subgraph DB["Database Layer"]
            PRIMARY[("Amazon RDS PostgreSQL<br/>Primary Database")]
            REPLICA[("RDS Read Replica<br/>Read Workloads")]
        end

        S3[("Amazon S3<br/>Uploaded Files / Stored Objects")]

        CW["Amazon CloudWatch<br/>Logs / Metrics / Alarms"]
    end

    USER --> CDN --> ALB
    ALB --> FE
    ALB --> BE

    ECR -. "Pull container images" .-> ECS

    BE --> PRIMARY
    BE --> REPLICA
    BE --> S3

    BE --> MQ
    MQ --> WORKER

    WORKER --> PRIMARY
    WORKER --> S3
    WORKER --> REDIS

    BE -. "Application logs" .-> CW
    WORKER -. "Worker logs" .-> CW
    FE -. "Container logs" .-> CW
```

> This diagram represents the production architecture and its intended service relationships. Optional components must be enabled and configured before they are considered active.

## 23.2 AWS Component Responsibilities

| AWS service / component | Responsibility |
|---|---|
| Amazon ECR | Stores versioned Docker images for backend and frontend services |
| Amazon ECS | Orchestrates container deployment and service management |
| AWS Fargate | Runs ECS tasks without requiring management of EC2 worker instances |
| Application Load Balancer (ALB) | Receives HTTP/HTTPS traffic and routes requests to healthy application targets |
| Backend ECS Service | Runs FastAPI and handles API requests, RAG, SQL, and application orchestration |
| Frontend ECS Service | Runs Nginx and serves the built React application |
| Celery Worker Service | Executes asynchronous tasks outside the API request lifecycle |
| RabbitMQ | Message broker that receives and distributes Celery tasks |
| Amazon RDS PostgreSQL | Primary relational database for application records and metadata |
| RDS Read Replica | Provides a separate read endpoint for supported read workloads |
| Amazon S3 | Object storage for uploaded documents and other persistent files |
| Redis | Optional caching and/or Celery result-backend component, depending on configuration |
| Amazon CloudWatch | Collects container logs and operational metrics and supports alarms |

## 23.3 Container Image Lifecycle: ECR → ECS → Fargate

The application uses Docker images to package its services.

1. The backend and frontend Docker images are built from their respective Dockerfiles.
2. The images are tagged using the Git commit SHA.
3. GitHub Actions authenticates with AWS using GitHub OIDC.
4. The workflow pushes the images to their corresponding ECR repositories.
5. ECS task definitions reference the new image tags.
6. ECS services deploy the updated task definitions.
7. ECS replaces tasks and waits for the services to become stable.

The Celery worker uses the backend image with a different container command, allowing the API and background worker to share application dependencies while running different processes.

**Why Fargate?**

Fargate provides serverless container execution. ECS manages task placement and service lifecycle, while AWS manages the underlying compute infrastructure.

This removes the need to manually provision and maintain EC2 instances for the application containers.

## 23.4 Application Load Balancer

The Application Load Balancer is the HTTP entry point for the application.

Its responsibilities include:

- Receiving incoming HTTP/HTTPS requests.
- Forwarding requests to the appropriate target group.
- Distributing requests across healthy backend targets.
- Performing health checks.
- Avoiding unhealthy targets when routing traffic.

The backend should not be exposed directly to unrestricted public traffic. Access should be controlled through the load balancer, security groups, and the configured network architecture.

## 23.5 Asynchronous Processing: Celery and RabbitMQ

Some operations can take longer than a normal HTTP request should remain open. Examples include document processing, OCR, ingestion, embedding generation, and other background workloads when implemented as asynchronous tasks.

Celery allows these operations to run in separate worker processes.

```mermaid
sequenceDiagram
    actor User
    participant API as FastAPI
    participant MQ as RabbitMQ
    participant Worker as Celery Worker
    participant S3 as Amazon S3
    participant DB as PostgreSQL

    User->>API: Submit processing request
    API->>MQ: Publish background task
    API-->>User: Return task acknowledgement

    MQ->>Worker: Deliver task
    Worker->>S3: Read source file when required
    Worker->>Worker: Extract / OCR / Chunk / Embed
    Worker->>DB: Persist processing results
    Worker-->>MQ: Acknowledge successful task
```

**Celery responsibilities:**

- Executes background tasks independently of FastAPI workers.
- Supports task queues and worker concurrency.
- Separates long-running processing from normal HTTP request handling.
- Allows workers to scale independently from the API service.

**RabbitMQ responsibilities:**

- Acts as the message broker.
- Receives task messages published by the API.
- Routes messages to the appropriate queues.
- Delivers messages to available Celery workers.

The API and worker services are separate ECS services, so their desired task counts can be adjusted independently.

## 23.6 Primary Database and Read Replica

The relational database layer separates write operations from supported read workloads.

```mermaid
flowchart TB
    APP["FastAPI Backend"]
    ROUTER["Database Access Layer"]

    PRIMARY[("RDS PostgreSQL<br/>Primary")]
    REPLICA[("RDS Read Replica")]

    APP --> ROUTER
    ROUTER -->|"INSERT / UPDATE / DELETE<br/>Transactions / Migrations"| PRIMARY
    ROUTER -->|"Eligible SELECT workloads"| REPLICA
    PRIMARY -. "Asynchronous replication" .-> REPLICA
```

**Primary database:**

- Handles application writes.
- Handles transactions that require the primary database.
- Receives schema migrations.
- Acts as the source database for replication.

**Read replica:**

- Provides a separate endpoint for supported read workloads.
- Can reduce read pressure on the primary database.
- Can be used for reporting or read-heavy operations where replication lag is acceptable.

Important considerations:

- Writes must go to the primary database.
- Read-after-write operations may need to use the primary to avoid replication-lag inconsistencies.
- A read replica is not automatically a replacement for a backup.
- Database routing must be implemented in the application or database access layer; creating a replica alone does not automatically distribute queries.

## 23.7 S3 Object Storage

Amazon S3 provides durable object storage for files that should not depend on the lifecycle of an ECS task.

Typical use cases include:

- Uploaded PDFs and documents.
- Original files used during ingestion.
- Processed artifacts where persistent object storage is required.
- Files shared between backend and worker tasks.

A typical file-processing flow is:

1. The API receives and validates the upload.
2. The source file is stored in S3.
3. The application records its object key and metadata.
4. A background task is published to RabbitMQ.
5. The worker retrieves the file from S3.
6. The worker processes the document and persists the resulting records and embeddings.

S3 bucket access should use IAM roles and least-privilege permissions. Public access should remain blocked unless explicitly required and secured.

## 23.8 RAG Retrieval and Reranking in Production

The production RAG workflow preserves the retrieval stages used by the application:

```mermaid
flowchart TB
    QUESTION["User Question"]
    EMB["Query Embedding"]
    SEARCH["Vector Search"]
    FILTER["Project / Metadata Filtering"]
    CANDIDATES["Candidate Chunks"]
    RERANK["Cross-Encoder Reranker"]
    CONTEXT["Final Context Selection"]
    LLM["LLM Generation"]
    ANSWER["Grounded Answer + Sources"]

    QUESTION --> EMB --> SEARCH --> FILTER
    FILTER --> CANDIDATES --> RERANK --> CONTEXT
    QUESTION --> LLM
    CONTEXT --> LLM --> ANSWER
```

The reranker improves the ordering of retrieved candidates by scoring their relevance against the original question.

The configured cross-encoder example is:

`BAAI/bge-reranker-v2-m3`

The reranker is distinct from the embedding model:

- Embeddings support efficient candidate retrieval.
- The reranker evaluates query-document relevance more directly.
- The LLM generates the final response using the selected context.

The vector backend remains controlled by the application's vector database configuration.

## 23.9 Text-to-SQL and Excel-to-SQL in Production

The production architecture supports two distinct SQL workflows.

**Text-to-SQL:**

1. The user submits a natural-language database question.
2. The backend resolves the selected database connection.
3. The application retrieves the accessible schema.
4. The LLM generates a candidate SQL query.
5. SQLGlot parses and validates the query.
6. Application guardrails enforce the configured read-only policy and limits.
7. The query executes through the selected SQL provider.
8. The application returns the query and its result.

**Excel-to-SQL:**

1. The user uploads an Excel workbook.
2. The backend extracts sheets and tabular data using OpenPyXL.
3. The application creates or loads the corresponding project-scoped SQLite database.
4. The schema is inspected.
5. The LLM generates SQL based on the user's question and available schema.
6. The SQL validator checks the generated query.
7. SQLite executes the validated query.
8. The application returns the result.

Excel-to-SQL uses the project-specific SQLite storage path. It should not be confused with the primary PostgreSQL database or the RDS read replica.

## 23.10 Network and Security Architecture

The AWS network should follow least-privilege access principles.

| Component | Recommended access |
|---|---|
| Application Load Balancer | Public ingress for configured HTTP/HTTPS traffic |
| Frontend / Backend ECS tasks | Private subnets where supported by the deployment |
| Celery workers | Private subnets; no direct public inbound access |
| RDS PostgreSQL | Private database subnets |
| RabbitMQ | Accessible only to authorized application and worker security groups |
| Redis | Private access from authorized services only |
| S3 | Access through IAM permissions and controlled network connectivity |

Security group relationships should follow these principles:

- ALB accepts traffic only on the configured listener ports.
- Application tasks accept inbound traffic from the ALB security group or explicitly authorized internal services.
- Workers accept no unrestricted public inbound traffic.
- RDS accepts PostgreSQL traffic only from authorized application security groups.
- RabbitMQ and Redis are not publicly exposed.
- ECS tasks use IAM task roles instead of embedded AWS credentials.
- Private subnet tasks require an appropriate outbound path, such as NAT Gateway or VPC endpoints, for the AWS services and external