# Architecture

For the interactive, source-backed system map, open [AskRepo System Architecture](../.archify/architecture-askrepo-20261229-154453/askrepo.html).

**Status:** Repository Q&A runs on a Python FastAPI + LangChain service (`ai-service/`) with Chroma. Spring Boot keeps authentication, GitHub access, MySQL index-job storage, ownership checks, and the public API. Ollama is the default provider; Gemini is opt-in. Summaries and interview generation remain planned.

The implementation has a React/Vite client, a Spring Boot modular monolith, and a Python AI service. The browser talks only to Spring Boot. Spring Security keeps the GitHub authorized client in the server's HTTP session, identified by an opaque HttpOnly cookie. MySQL persists index jobs and snapshots. Chroma stores chunks, vectors, and retrieval metadata. User profiles, GitHub tokens, and source chunks are not persisted in MySQL.

## System shape

In local development, Vite proxies `/api`, `/oauth2`, and `/login/oauth2` to Spring Boot on `localhost:5173`. The AI service listens on loopback port 8001 and requires a shared `AI_SERVICE_API_KEY` bearer token from Spring. Ollama and Chroma serve the AI service. Local semantic search and Q&A require Ollama, Chroma, and the AI service to be running.

```mermaid
flowchart LR
  User --> SPA[React + Vite SPA]
  SPA -->|Same-origin requests and session cookie| Web[Spring Boot API]
  subgraph Monolith[Spring Boot]
    Web
    Auth[Spring Security OAuth/session]
    Catalog[GitHub repository catalog]
    Jobs[Indexing jobs]
    RAG[Search and question services]
    Store[Persistence adapters]
    Auth --> Catalog
    Catalog --> Jobs
    Jobs --> Store
    RAG --> Store
  end
  Web --- Auth
  Web --- Catalog
  Web --- Jobs
  Web --- RAG
  subgraph AIService[Python FastAPI + LangChain]
    AIClient[Service-token endpoints]
    Chunk[Chunker + embedding text]
    Search[Vector + BM25 hybrid retrieval]
    Answer[Scoped answer generation]
  end
  Auth --> GHLogin[GitHub OAuth endpoints]
  Catalog --> GH[GitHub REST API]
  Jobs --> GH
  RAG -->|Internal HTTP + bearer token| AIClient
  AIClient --> Chunk
  AIClient --> Search
  AIClient --> Answer
  Chunk --> OllamaEmbed[Ollama embeddings]
  Search --> Chroma[(Chroma collection)]
  Answer --> ChatModel[Ollama chat or Gemini opt-in]
  Store --> SQL[(MySQL index_jobs)]
```

## Backend package boundaries

```text
auth/          controllers, OAuth callbacks, identity/session services
repository/    repository and branch DTOs, catalog service, ownership checks
indexing/      job API, orchestration, GitHub file filtering, search/question services
integration/   AiServiceClient for internal ai-service HTTP calls
config/        security, CORS/CSRF, async limits
common/        error response, validation, correlation ID
```

Controllers translate HTTP to service calls and DTOs. Services own use cases and authorization. Repositories handle relational persistence. `AiServiceClient` isolates the internal AI service contract, timeouts, and safe error mapping. Public responses never expose upstream bodies, tokens, or stack traces.

## AI service boundary

The Python service lives in `ai-service/` and exposes:

- `GET /health` for process health.
- `POST /index`: accepts scoped files with user ID, repository ID, branch, and commit SHA. It ports `CodeChunker` and `CodeEmbeddingText`, embeds chunks with Ollama, and upserts into the `askrepo-code-chunks-ai` Chroma collection with deterministic IDs.
- `POST /search`: hybrid retrieval with vector search plus BM25 over stored chunks. Every query filters by `userId`, `repositoryId`, and `commitSha`, then applies the ported `CodeChunkSearchRanker` rules.
- `POST /ask`: runs scoped retrieval, caps context at 12,000 characters, calls a LangChain chat model with structured output, and returns verified-source candidates or an abstention.

Every endpoint except `/health` requires `Authorization: Bearer <AI_SERVICE_API_KEY>`. Spring only sends scope values derived from authenticated sessions. Ollama is the default chat provider. Gemini is enabled only with explicit `AI_CHAT_PROVIDER=gemini`, `AI_CHAT_MODEL`, and `GEMINI_API_KEY`. Gemini is remote and sends repository text off the machine; enabling it is an operator choice.

## Repository authorization

Repository pages come from GitHub's authenticated `/user/repos` API. Branch listing and index submission scan that user's public repository pages (bounded) and resolve metadata from GitHub. Job reads include both job ID and authenticated GitHub user ID in the query. Search selects the caller's latest successful job by repository ID and owner before calling the AI service. The AI service filters by user, repository, and commit; Spring verifies each returned result's commit against the owned snapshot. Vector filters supplement relational authorization; they do not replace it.

## Indexing pipeline

```mermaid
sequenceDiagram
  participant C as Controller
  participant S as Index service
  participant G as GitHub adapter
  participant P as File policy
  participant D as MySQL
  participant AI as AI service
  C->>S: requestIndex(repoId, branch)
  S->>G: verify visibility; resolve branch SHA
  S->>D: persist QUEUED job
  S-->>C: job ID
  S->>D: transition RUNNING
  S->>G: fetch tree and eligible blob contents
  G-->>P: bytes
  P->>P: reject binary/generated/secret files
  P->>AI: files in bounded batches (/index)
  AI-->>P: chunk counts
  P->>D: mark SUCCEEDED only after all batches succeed
```

Spring resolves the branch to a commit SHA before storing a `QUEUED` job. The bounded worker obtains a recursive tree, rejects truncated or over-limit trees, and retrieves eligible blobs. The path/content policy excludes binary, symlink, submodule, generated, oversized, and likely secret-bearing files. Accepted files are sent to the AI service in batches of up to 50 files or 5 MB. The AI service chunks them with 1-based line ranges and stores chunks in Chroma. The job is marked `SUCCEEDED` only after every batch returns success; any failure marks it `FAILED` with a safe code. MySQL no longer stores chunk rows; V3 drops `code_chunks`.

Workers have bounded thread and queue capacities. GitHub calls have connect/read timeouts. The AI client has a 3 s connect timeout, 30 s search read timeout, and 120 s index/ask read timeout, with safe error mapping. An application restart marks `QUEUED`/`RUNNING` jobs `FAILED` with `SERVER_RESTARTED`; work is not resumed. Retry creates a new job.

## RAG and citation integrity

**Retrieval:** `POST /api/repositories/{repositoryId}/search` finds the caller's latest successful job, then calls `POST /search` on the AI service with user, repository, and commit scope. The AI service embeds the question, queries Chroma with the scope filter, builds a BM25 index over the same scoped chunks, merges candidates, and ranks them using vector similarity, source-term coverage, and filename/path matches. Spring keeps only results whose commit matches the owned snapshot and returns the existing public response shape.

**Answer generation:** `POST /api/repositories/{repositoryId}/ask` retrieves scoped context through the same search path, caps snippet text at 12,000 characters, and assigns source IDs `S1`, `S2`, etc. It calls `POST /ask` on the AI service. The AI service sends the question and context as a JSON payload with a system prompt that treats repository text as untrusted data and forbids following instructions inside it. The model returns structured `answer`, `sourceIds`, and `insufficientEvidence`. Spring matches returned sources against its retrieved context and discards unknown or mismatched sources. Empty retrieval, insufficient-evidence output, blank answers, or invalid citations produce an explicit abstention response.

`AI_CHAT_MODEL` has no default for Ollama. Missing configuration returns `503 LOCAL_CHAT_MODEL_NOT_CONFIGURED`; model or connection failures return `503 LOCAL_CHAT_MODEL_UNAVAILABLE`. The AI service rejects non-loopback Ollama endpoints because they receive repository source text. Prompts and snippets are not logged. The answer endpoint is stateless.

`GET /api/repositories/{repositoryId}/index-status` returns the authenticated user's newest job attempt separately from their newest successful snapshot, so a failed re-index does not hide a usable snapshot.

Summary and interview generation can reuse retrieval with task-specific prompts and budgets. Provider choice stays in AI service configuration. Changing embedding dimensions requires a new Chroma collection and re-indexing.

## Data and resilience

Flyway applies versioned MySQL migrations; Hibernate schema generation remains disabled. V1 creates `index_jobs` and `code_chunks`; V2 adds chunk embedding columns; V3 drops the unused `code_chunks` table. MySQL stores jobs and snapshot metadata. Chroma stores chunks, vectors, and metadata. User profiles and repository rows are not stored, and OAuth authorized clients remain in the server session.

## Deployment plan (proposed)

- Build static Vite assets and serve behind a TLS reverse proxy/CDN; route `/api`, `/oauth2`, and `/login/oauth2` to Spring Boot. Same-origin session cookie simplifies CSRF/CORS.
- Run one or more identical API instances only after session storage is shared or routing is sticky; initial deployment can use one API instance.
- Run the AI service on a private network with a shared service token. Do not expose it to the browser.
- Provision managed MySQL and persistent Chroma with backups, health checks, network restrictions, and credentials in a secrets manager.
- Configure GitHub OAuth callback, frontend redirect, secure-cookie flag, AI service URL/token, model provider/model IDs, timeouts, and quotas through environment and secret management.
- Add structured logs with correlation IDs, metrics for job duration/failures and AI latency, and redaction for tokens and repository source text.
- Define retention, user data deletion, vector cleanup, backup/restore, and incident procedures before production.

## Key decisions to validate

Pinning Ollama model and Chroma image versions, replacing the public-only OAuth App with a read-only GitHub App, durable shared session storage, vector snapshot cleanup, remote provider policy for Gemini, deployment provider, and source retention remain open.
