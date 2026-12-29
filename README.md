# AskRepo

AskRepo is a local-first repository assistant that connects GitHub authentication, bounded source indexing, hybrid code search, and evidence-grounded question answering.

Users sign in with GitHub, select a public repository and branch, index an immutable commit snapshot, search repository code, and ask natural-language questions. Answers are returned with file paths and 1-based line ranges only when citations can be verified against retrieved context.

> AskRepo is a development application. MySQL, Chroma, Ollama, and Gemini configuration determine which features are available.

## Table of contents

- [Capabilities](#capabilities)
- [Architecture](#architecture)
- [RAG and indexing flow](#rag-and-indexing-flow)
- [Technology stack](#technology-stack)
- [Repository layout](#repository-layout)
- [Prerequisites](#prerequisites)
- [Local setup](#local-setup)
- [Configuration](#configuration)
- [API](#api)
- [Testing](#testing)
- [Security and privacy](#security-and-privacy)
- [Known limitations](#known-limitations)
- [Documentation](#documentation)

## Capabilities

### Implemented

- GitHub OAuth 2.0 sign-in with the `read:user` and `public_repo` scopes.
- Server-side GitHub sessions and an HttpOnly `JSESSIONID` cookie.
- Paginated public repository and branch discovery.
- Asynchronous, owner-checked repository indexing.
- Commit-pinned snapshots with job progress, counts, timestamps, and safe error codes.
- Binary, symlink, submodule, generated, oversized, and likely secret-bearing file filtering.
- Overlapping source chunks with 1-based line ranges and path/declaration context.
- Deterministic chunk IDs and Chroma upserts for idempotent indexing.
- Hybrid retrieval combining vector similarity, BM25 keyword search, and path/source ranking.
- Repository/owner/commit-scoped search and answer generation.
- Citation verification that rejects unknown, mismatched, or unsupported source claims.
- Ollama embeddings and Ollama or opt-in Gemini chat.
- React UI for authentication, repository selection, indexing status, search, and answers.

### Not implemented

- Private repository support.
- Repository summaries and interview questions.
- Saved conversations or conversation history.
- GitHub App-based authorization.
- Durable external session storage or shared distributed indexing.
- Automated retention, deletion, backup, or snapshot cleanup.

## Architecture

### Interactive architecture diagram

The source-backed architecture diagram is available as [AskRepo architecture](.archify/architecture-askrepo-20261229-154453/askrepo.html).

It covers the browser, React client, Spring Boot API, GitHub OAuth/API, MySQL, FastAPI AI service, Ollama, Chroma, and optional Gemini integration.

```mermaid
flowchart LR
  U[Developer browser] --> C[React 19 + Vite SPA]
  C -->|Same-origin requests, HttpOnly session, CSRF| B[Spring Boot 3.5 API]

  B -->|OAuth 2.0| GH[GitHub OAuth/API]
  B -->|JPA and Flyway| DB[(MySQL 8)]
  B -->|Bearer-authenticated HTTP| AI[FastAPI AI service]

  AI -->|Embeddings and optional chat| OL[Ollama]
  AI -->|Scoped upsert and query| CH[(Chroma)]
  AI -->|Optional chat provider| GM[Gemini]

  subgraph ApplicationRuntime[Local application runtime]
    C
    B
    DB
    AI
    CH
    OL
  end
```

### Component responsibilities

| Component | Responsibility |
|---|---|
| React/Vite client | Repository and branch UI, session state, CSRF handling, API calls, indexing and answer presentation |
| Spring Boot API | GitHub OAuth/session, public API, authorization, repository and branch access, indexing orchestration, MySQL state, AI client |
| GitHub | OAuth identity and public repository metadata, branches, trees, and blob contents |
| MySQL | Durable `index_jobs` records and successful snapshot state |
| FastAPI AI service | Batch validation, source chunking, embedding text, Ollama embedding calls, Chroma operations, hybrid search, chat generation |
| Chroma | Chunk text, vectors, and owner/repository/branch/commit metadata |
| Ollama | Embedding model and default local chat model |
| Gemini | Optional remote chat provider; repository text is sent to Google when enabled |

### Backend boundaries

The Spring Boot application is a modular monolith:

```text
auth/          OAuth callbacks, session identity, auth endpoints
repository/    GitHub repository and branch access
indexing/      Jobs, file policy, search, Q&A, DTOs, and orchestration
integration/   Shared bearer-token HTTP client for the AI service
config/        Security, CORS/CSRF, HTTP, executor, and application settings
common/        API exception mapping and shared error responses
```

Controllers translate HTTP requests into authenticated use cases. Services enforce ownership and orchestration. JPA repositories persist job state. The AI client owns internal timeouts and safe upstream error mapping.

### Trust and persistence boundaries

- The browser sends requests only to Spring Boot; Vite proxies API and OAuth routes during local development.
- The GitHub access token remains in the server-side OAuth session.
- Spring uses a shared bearer API key to call the private AI service.
- MySQL stores index-job state, not repository source chunks.
- Chroma stores chunk text and vectors, scoped by GitHub user ID, repository ID, branch, and commit SHA.
- Repository text is treated as untrusted prompt input.
- The AI service has no public browser routes in the normal architecture.

## RAG and indexing flow

### Indexing

```mermaid
sequenceDiagram
  participant UI as React client
  participant API as Spring Boot
  participant GH as GitHub REST
  participant SQL as MySQL
  participant AI as AI service
  participant CH as Chroma

  UI->>API: Start index (repository, branch)
  API->>GH: Verify public repository and resolve branch
  GH-->>API: Immutable commit SHA
  API->>SQL: Create QUEUED job
  API-->>UI: 202 job ID
  API->>SQL: Mark RUNNING
  API->>GH: Fetch recursive tree and eligible blobs
  GH-->>API: Source bytes
  API->>API: Apply path and content policy
  API->>AI: POST /index in bounded batches
  AI->>AI: Chunk, add path/context, embed
  AI->>CH: Upsert deterministic chunk IDs
  CH-->>AI: Stored
  AI-->>API: Chunk count
  API->>SQL: Mark SUCCEEDED or FAILED
```

1. Spring verifies that the repository is public and visible to the authenticated GitHub identity.
2. The selected branch is resolved to a commit SHA.
3. A `QUEUED` job is created and an in-process worker transitions it to `RUNNING`.
4. The worker retrieves a bounded recursive tree, then filters and fetches eligible blobs.
5. Accepted files are sent to `/index` in batches of at most 50 files or 5 MB.
6. The AI service creates overlapping chunks, embeds path/context-aware text, and upserts Chroma by deterministic IDs.
7. Spring marks the job `SUCCEEDED` only after every batch succeeds.
8. A restart marks unfinished jobs `FAILED` with `SERVER_RESTARTED`.

### Search

```mermaid
sequenceDiagram
  participant UI as React client
  participant API as Spring Boot
  participant SQL as MySQL
  participant AI as AI service
  participant CH as Chroma

  UI->>API: POST search question
  API->>SQL: Find latest successful owned snapshot
  API->>AI: Search with owner, repository, commit
  AI->>CH: Embed question and vector query
  CH-->>AI: Scoped candidates
  AI->>AI: Add BM25 and rank candidates
  AI-->>API: Snippets and source metadata
  API->>API: Reject mismatched commit or invalid location
  API-->>UI: Bounded search results
```

Retrieval is always filtered by GitHub user, repository ID, and commit SHA. Spring repeats ownership and commit checks before returning public results.

### Question answering

1. Spring resolves the latest successful snapshot owned by the caller.
2. Retrieval produces bounded snippets and source locations.
3. Spring caps answer context at 12,000 characters and assigns source IDs (`S1`, `S2`, ...).
4. The AI service receives the question and source text as structured context.
5. Repository text is marked as untrusted data and the model is instructed not to follow embedded instructions.
6. Spring verifies every returned source against the exact retrieved file, range, commit, and snippet.
7. If retrieval or citations are insufficient, AskRepo returns an explicit insufficient-evidence answer.

## Technology stack

| Area | Technology |
|---|---|
| Frontend | React 19, Vite 8, plain CSS, JavaScript |
| Backend | Java 21, Spring Boot 3.5.16, Spring Security OAuth2, Spring Data JPA, Flyway |
| Database | MySQL 8 |
| AI service | Python 3.11+, FastAPI, Uvicorn, Pydantic, httpx |
| Retrieval | LangChain core, Ollama embeddings, Chroma, vector search, BM25 |
| Chat | Ollama by default; Gemini opt-in |
| Testing | JUnit/Mockito, pytest, Node test runner |

## Repository layout

```text
.
├── ai-service/
│   ├── app/
│   │   ├── main.py          FastAPI routes and dependency wiring
│   │   ├── config.py        Environment settings and limits
│   │   ├── auth.py          Shared-secret bearer check
│   │   ├── chunker.py       Overlapping source chunks
│   │   ├── embedding_text.py
│   │   ├── embeddings.py    Ollama embedding client
│   │   ├── vector_store.py  Chroma adapter
│   │   ├── indexing.py      Chunk IDs and vector upserts
│   │   ├── search.py        Scoped vector/BM25 retrieval
│   │   ├── answers.py       Chat provider and structured output
│   │   └── questions.py     Context and citation validation
│   └── tests/
├── backend/
│   ├── src/main/java/com/askrepo/
│   │   ├── auth/            OAuth and session endpoints
│   │   ├── common/          Safe error mapping
│   │   ├── config/          Security and application configuration
│   │   ├── indexing/        Jobs, retrieval, Q&A, and policy
│   │   ├── integration/     AI service HTTP client
│   │   └── repository/      GitHub repository/branch access
│   └── src/main/resources/
│       ├── application.yml
│       └── db/migration/
├── client/
│   └── src/
│       ├── components/
│       └── services/
├── docs/
├── .archify/
└── .env.example
```

## Prerequisites

- Java 21
- Maven Wrapper, included at `backend/mvnw` / `backend/mvnw.cmd`
- Node.js 20.19+ or 22.12+
- npm
- Python 3.11+
- `uv` or another Python environment manager
- MySQL 8
- Ollama
- Chroma
- A GitHub OAuth App
- Docker Desktop with Docker Compose

## Docker Compose deployment

The root `Dockerfile` builds the React client and packages it into the Spring Boot app, so the browser UI, OAuth flow, and API share one origin. `compose.yaml` runs the full stack with MySQL, FastAPI, Ollama, and Chroma. MySQL, Chroma, and Ollama data use named Docker volumes. Ollama and Chroma are not published to the host; the AI service is bound to host loopback only.

1. Copy `.env.example` to `.env`.
2. Replace `DB_PASSWORD`, `MYSQL_ROOT_PASSWORD`, and `AI_SERVICE_API_KEY` with unique local secrets. Set the GitHub OAuth client ID and secret. Set `AI_CHAT_MODEL` to an installed chat model tag.
3. Configure the GitHub OAuth App callback as `http://localhost:8080/login/oauth2/code/github`.
4. Start the stack and pull models:

```powershell
docker compose up --build -d
docker compose exec ollama ollama pull nomic-embed-text
docker compose exec ollama ollama pull <chat-model-tag>
docker compose restart ai-service
```

Open `http://localhost:8080`. Check API health at `http://localhost:8080/api/health` and AI health at `http://localhost:8001/health`.

Use `docker compose logs -f backend ai-service` to inspect service logs. `docker compose down` stops containers but preserves data. **`docker compose down -v` deletes the MySQL, Chroma, and Ollama volumes.**

### Railway free demo with local AI

The root Dockerfile is also the Railway backend image: it bundles the client into Spring Boot and listens on Railway's injected `PORT`. Deploy that service and a Railway MySQL service; configure Spring's database, GitHub OAuth, and secure-cookie variables in Railway. Set the GitHub callback and `FRONTEND_URL` to the Railway public app URL.

Railway's free service resources are not sufficient for this app's local Ollama workload. Run the AI containers on your own PC instead:

```powershell
docker compose up --build -d ollama chroma ai-service
cloudflared tunnel --url http://127.0.0.1:8001
```

Set Railway's `AI_SERVICE_URL` to the temporary HTTPS URL printed by `cloudflared`, and set the same strong `AI_SERVICE_API_KEY` in Railway and your local `.env`. The tunnel URL changes when restarted, and your PC must remain on for AI features. The Railway free plan may sleep or stop services when its monthly resource allowance is exhausted; this is a demo setup, not production hosting.

## Local setup (without Docker)

Run MySQL, Ollama, Chroma, FastAPI, Spring Boot, and Vite in that order.

### 1. Configure MySQL

```sql
CREATE DATABASE IF NOT EXISTS askrepo
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS 'askrepo_app'@'localhost'
  IDENTIFIED BY 'replace-with-a-local-password';

GRANT ALL PRIVILEGES ON askrepo.* TO 'askrepo_app'@'localhost';
```

Set the Spring process variables:

```powershell
$env:DB_URL = 'jdbc:mysql://localhost:3306/askrepo?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC'
$env:DB_USERNAME = 'askrepo_app'
$env:DB_PASSWORD = 'replace-with-a-local-password'
```

Spring applies Flyway migrations `V1`, `V2`, and `V3` at startup. `V3` removes the old MySQL chunk table because source chunks now live in Chroma.

### 2. Configure GitHub OAuth

Create a GitHub OAuth App with:

- Homepage URL: `http://localhost:5173`
- Authorization callback: `http://localhost:5173/login/oauth2/code/github`

Set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `GITHUB_REDIRECT_URI` for Spring. Vite proxies `/api`, `/oauth2`, and `/login/oauth2` to Spring and preserves the same-origin session cookie.

### 3. Start Ollama

```powershell
ollama pull nomic-embed-text
ollama pull <chat-model-tag>
ollama serve
```

Use `ollama list` to obtain the exact chat model tag.

### 4. Start Chroma

```powershell
docker run -d --name askrepo-chroma `
  -p 8000:8000 `
  -v askrepo_chroma:/data `
  ghcr.io/chroma-core/chroma:1.0.0
```

Restart it later with:

```powershell
docker start askrepo-chroma
```

### 5. Start the AI service

```powershell
cd ai-service
uv venv .venv
uv pip install --python .venv -r requirements.txt

$env:AI_SERVICE_API_KEY = 'replace-with-a-local-service-secret'
$env:AI_EMBEDDING_MODEL = 'nomic-embed-text'
$env:OLLAMA_BASE_URL = 'http://localhost:11434'
$env:CHROMA_HOST = 'localhost'
$env:CHROMA_PORT = '8000'
$env:AI_CHAT_PROVIDER = 'ollama'
$env:AI_CHAT_MODEL = '<chat-model-tag>'

.venv\Scripts\python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001
```

Check:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
```

### 6. Start Spring Boot

Set shared database, OAuth, frontend, and AI values:

```powershell
$env:GITHUB_CLIENT_ID = 'replace-with-local-oauth-client-id'
$env:GITHUB_CLIENT_SECRET = 'replace-with-local-oauth-client-secret'
$env:GITHUB_REDIRECT_URI = 'http://localhost:5173/login/oauth2/code/github'
$env:FRONTEND_URL = 'http://localhost:5173'
$env:SESSION_COOKIE_SECURE = 'false'
$env:AI_SERVICE_URL = 'http://localhost:8001'
$env:AI_SERVICE_API_KEY = 'replace-with-a-local-service-secret'

cd backend
.\mvnw.cmd spring-boot:run
```

Check:

```powershell
Invoke-RestMethod http://localhost:8080/api/health
```

### 7. Start the React client

```powershell
cd client
npm ci
npm run dev
```

Open `http://localhost:5173`.

## Configuration

Copy `.env.example` for a reference. Spring and FastAPI read process environment variables; neither automatically loads a `.env` file.

### Backend

| Variable | Default / purpose |
|---|---|
| `DB_URL`, `DB_USERNAME`, `DB_PASSWORD` | Required MySQL settings |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | GitHub OAuth App credentials |
| `GITHUB_REDIRECT_URI` | OAuth callback |
| `FRONTEND_URL` | `http://localhost:5173` |
| `SESSION_COOKIE_SECURE` | `false` for local HTTP |
| `AI_SERVICE_URL` | `http://localhost:8001` |
| `AI_SERVICE_API_KEY` | Must match the AI service |
| `AI_SERVICE_*_TIMEOUT_SECONDS` | Connect, ask, search, and index timeouts |
| `INDEX_MAX_*` | File, byte, tree, duration, job, and page limits |
| `INDEX_WORKER_*` | In-process worker core size, max size, and queue capacity |

### AI service

| Variable | Default / purpose |
|---|---|
| `AI_SERVICE_API_KEY` | Required shared bearer token |
| `OLLAMA_BASE_URL` | `http://localhost:11434`; loopback only |
| `AI_EMBEDDING_MODEL` | `nomic-embed-text` |
| `AI_CHAT_PROVIDER` | `ollama` or `gemini` |
| `AI_CHAT_MODEL` | Chat model tag; required for Ollama/Gemini Q&A |
| `GEMINI_API_KEY` | Required only for Gemini |
| `CHROMA_HOST`, `CHROMA_PORT` | Chroma endpoint |
| `AI_CHROMA_COLLECTION` | `askrepo-code-chunks-ai` |
| `AI_EMBEDDING_BATCH_SIZE` | `32` |
| `INDEX_CHUNK_CHARS`, `INDEX_CHUNK_OVERLAP_CHARS` | Chunk size and overlap |

Changing the embedding model or dimensions requires a new Chroma collection and re-indexing.

### Ollama and Gemini

Ollama is the default chat and embedding provider. The embedding model and chat model are separate.

Gemini can be enabled with:

```powershell
$env:AI_CHAT_PROVIDER = 'gemini'
$env:AI_CHAT_MODEL = 'gemini-2.0-flash'
$env:GEMINI_API_KEY = 'replace-with-a-gemini-key'
```

Gemini sends repository source text and questions to Google. Only enable it for repositories and policies that permit remote processing. Embeddings still use Ollama.

## API

Public API routes use `/api`. Unsafe Spring routes require the CSRF token from `GET /api/auth/csrf`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | API process health |
| `GET` | `/api/auth/me` | Current authenticated GitHub identity |
| `GET` | `/api/auth/csrf` | CSRF header name and token |
| `POST` | `/api/auth/logout` | End the server session |
| `GET` | `/oauth2/authorization/github` | Start GitHub OAuth |
| `GET` | `/login/oauth2/code/github` | OAuth callback |
| `GET` | `/api/repositories?page=0&size=30` | Public repositories |
| `GET` | `/api/repositories/{repositoryId}/branches?page=0&size=100` | Repository branches |
| `POST` | `/api/index-jobs` | Queue `{ "githubRepositoryId": 42, "branch": "main" }` |
| `GET` | `/api/index-jobs/{jobId}` | Owned job status |
| `GET` | `/api/repositories/{repositoryId}/index-status` | Latest attempt and successful snapshot |
| `POST` | `/api/repositories/{repositoryId}/search` | Hybrid source search |
| `POST` | `/api/repositories/{repositoryId}/ask` | Grounded repository answer |

### Internal AI routes

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | AI process health |
| `POST` | `/index` | Chunk, embed, and upsert a scoped snapshot |
| `POST` | `/search` | Vector and BM25 hybrid retrieval |
| `POST` | `/ask` | Chat generation and citation candidates |

The AI routes require `Authorization: Bearer <AI_SERVICE_API_KEY>`. They are not called directly by the browser.

## Testing

```powershell
# Backend
cd backend
.\mvnw.cmd test

# AI service
cd ai-service
.venv\Scripts\python -m pytest -q

# Client
cd client
npm ci
npm test
npm run build
```

Representative verification in this workspace:

- Backend Maven test suite: passed.
- AI service: pytest suite passed.
- Client: Node tests passed and Vite production build passed.

Live MySQL startup, Ollama inference, Chroma storage, Gemini calls, GitHub OAuth, and the complete browser flow require external local credentials or services and should be verified separately.

## Security and privacy

- CSRF protection is enabled for cookie-authenticated state-changing requests.
- OAuth authorized clients and GitHub tokens stay in the server-side HTTP session.
- Public API responses do not expose provider keys, OAuth tokens, upstream bodies, or stack traces.
- Repository and job reads require authenticated ownership.
- The AI service requires a shared bearer token.
- Ollama endpoints are restricted to loopback configuration.
- Repository text is never inserted as a trusted system instruction.
- Q&A responses require exact source-citation verification.
- AI prompts and repository snippets should not be added to logs in production.
- Chroma, MySQL, backups, logs, and source data require retention and access controls.

## Known limitations

- Public repositories only.
- OAuth sessions and in-process indexing are not shared across multiple Spring instances.
- A backend restart fails unfinished jobs; work is not resumed.
- Q&A is stateless and does not persist chat history.
- No automated vector retention or repository deletion.
- Heuristic secret filtering is not a secret-detection guarantee.
- Large repositories may exceed tree, file, byte, duration, or queue limits.
- Embedding dimension changes require a new Chroma collection.
- Gemini is remote and sends repository source text off the machine.
- Production deployment, session durability, backups, monitoring, and rate limiting require additional work.

## Documentation

- [Architecture details](docs/ARCHITECTURE.md)
- [Project specification](docs/PROJECT_SPEC.md)
- [API reference](docs/API.md)
- [AI service reference](docs/AI_SERVICE.md)
- [Database notes](docs/DATABASE.md)
- [Interview notes](docs/INTERVIEW_NOTES.md)
