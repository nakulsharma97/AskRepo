# AskRepo

AskRepo helps you understand a public GitHub repository. You sign in with GitHub, pick a repository and branch, index the code, search it, and ask questions. Answers link back to the source files and line ranges that support them.

## What AskRepo does

Main features in the current code:

- **GitHub sign-in.** Spring Security uses OAuth 2.0 with the `read:user` and `public_repo` scopes. The GitHub token stays in the server-side session and is never sent to the browser.
- **Public repository browsing.** Lists the signed-in user's public repositories and branches with pagination.
- **Asynchronous indexing.** Queues an indexing job for a repository branch. The job resolves the branch to a commit SHA, downloads eligible files from GitHub, filters unsafe or generated files, and sends accepted files to the AI service.
- **Job status and recovery.** Shows job progress, counts, and safe error codes. After a reload, the UI shows the latest job attempt and the latest successful snapshot separately. Interrupted jobs are marked failed on restart.
- **Vector storage in Chroma.** The AI service chunks files, builds path/language/declaration context, embeds chunks with Ollama, and stores them in a Chroma collection with deterministic IDs. Re-running indexing does not create duplicate IDs.
- **Hybrid code search.** Search combines vector search and BM25 keyword search over stored chunks. Every query is filtered by user ID, repository ID, and commit SHA, then ranked by semantic and path/source matches.
- **Repository Q&A.** Uses the latest successful snapshot, caps context at 12,000 characters, calls a chat model, and returns citations only for sources that match the retrieved context. If there is no evidence, or citations are invalid, it returns an explicit insufficient-evidence response.
- **Ollama by default, Gemini as an optional chat provider.** Embeddings always use Ollama. Chat can use Ollama or, if explicitly enabled, Gemini.

Not implemented in the current code: repository summaries, interview questions, private repositories, saved conversations, and conversation history. The UI shows "Conversations" as disabled.

## Architecture

AskRepo has three applications:

- **React + Vite client** in `client/`. It calls only Spring Boot through a same-origin proxy.
- **Spring Boot API** in `backend/`. It owns GitHub OAuth, sessions, GitHub API access, MySQL index jobs, ownership checks, and the public API responses.
- **Python FastAPI + LangChain service** in `ai-service/`. It owns chunking, embeddings, Chroma storage, hybrid retrieval, and answer generation.

MySQL stores index jobs only. Chunks, vectors, and retrieval metadata live in Chroma.

```mermaid
flowchart LR
  U[User] --> FE[React + Vite client]
  FE -->|Same-origin session cookie| API[Spring Boot API]
  API --> AUTH[GitHub OAuth and session]
  API --> GH[GitHub REST API]
  API --> DB[(MySQL: index_jobs)]
  API -->|Internal HTTP + bearer token| AI[FastAPI + LangChain service]
  AI --> EMB[Ollama embeddings]
  AI --> VS[(Chroma collection askrepo-code-chunks-ai)]
  AI --> CHAT[Ollama chat or Gemini opt-in]
```

### RAG flow

1. The user starts an indexing job for a public repository and branch.
2. Spring resolves the branch to a commit SHA, fetches the tree and eligible blobs, and filters binary, generated, oversized, and likely secret-bearing files.
3. Spring sends accepted files to the AI service `POST /index` in batches (up to 50 files or 5 MB per batch).
4. The AI service chunks files into overlapping chunks with 1-based line ranges, adds file path, language, and Java declaration context, embeds each chunk with Ollama, and upserts it into Chroma with a deterministic `askrepo-<sha256>` ID.
5. Spring marks the job `SUCCEEDED` only after every batch succeeds. A failed batch marks the job `FAILED`.
6. On search, Spring checks that the caller owns the latest successful job for the repository, then calls the AI service `POST /search` with user, repository, and commit scope. The AI service runs vector search plus BM25 over the same scoped chunks, merges candidates, ranks them, and returns snippets and scores. Spring drops any result whose commit does not match the owned snapshot.
7. On ask, Spring retrieves scoped context, caps snippet text at 12,000 characters, assigns source IDs (`S1`, `S2`, ...), and calls the AI service `POST /ask`. The AI service sends the question and context as untrusted data to the chat model with structured output. Spring verifies returned sources against its retrieved context before returning citations.

## Tech stack

| Area | Technology |
|---|---|
| Frontend | React 19, Vite 8, plain CSS, Node.js |
| Backend | Java 21, Spring Boot 3.5.16, Spring Web, Spring Security OAuth2, Spring Data JPA, Spring Validation, Actuator, Flyway |
| Database | MySQL 8 |
| AI service | Python 3.11+, FastAPI, Uvicorn, Pydantic, httpx, Chroma client, LangChain (`langchain-core`, `langchain-ollama`, `langchain-google-genai`) |
| Vector store | Chroma |
| Embeddings | Ollama (`nomic-embed-text` by default) |
| Chat | Ollama by default; Gemini optional |
| Tests | JUnit/Mockito, pytest, Node test runner |

## Folder structure

```text
.
├── ai-service/
│   ├── app/
│   │   ├── main.py            FastAPI app and routes
│   │   ├── config.py          Environment settings and limits
│   │   ├── auth.py            Shared-secret bearer check
│   │   ├── schemas.py         Request and response models
│   │   ├── chunker.py         Overlapping 1-based line chunks
│   │   ├── embedding_text.py  Path, language, declaration context
│   │   ├── embeddings.py      Ollama /api/embed client
│   │   ├── vector_store.py    Chroma collection wrapper
│   │   ├── indexing.py        /index logic and vector ID
│   │   ├── search.py          Vector + BM25 retrieval and ranking
│   │   ├── answers.py         LangChain chat model and prompt
│   │   ├── questions.py       Context cap and citation check
│   │   └── errors.py         Safe error envelope
│   ├── tests/
│   ├── requirements.txt
│   ├── pyproject.toml
│   └── README.md
├── backend/
│   ├── src/main/java/com/askrepo/
│   │   ├── auth/              OAuth/session endpoints
│   │   ├── common/            Error mapper
│   │   ├── config/            Security and HTTP config
│   │   ├── health/            /api/health
│   │   ├── indexing/          Jobs, search, Q&A, reasoning DTOs
│   │   ├── integration/       AiServiceClient (timeouts, errors)
│   │   └── repository/        GitHub repository/branch access
│   ├── src/main/resources/
│   │   ├── application.yml
│   │   └── db/migration/      V1, V2, V3 Flyway migrations
│   ├── src/test/
│   └── pom.xml
├── client/
│   ├── src/
│   │   ├── App.jsx
│   │   ├── components/        Sidebar, repository card, answer panel
│   │   └── services/          API calls and messages
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── docs/
├── .env.example
└── README.md
```

## Prerequisites

- **Java 21** (tested with 21.0.11). The Maven Wrapper `backend/mvnw` is included.
- **Node.js 20.19+ or 22.12+** and npm (tested with Node 24.16.0, npm 11.13.0).
- **Python 3.11+** and **uv** (tested with Python 3.14.0, uv 0.12.13).
- **MySQL 8** running locally on port 3306.
- **Ollama** for embeddings and, by default, chat.
- **Chroma** running locally (Docker command below).
- **GitHub OAuth App** credentials.

## GitHub OAuth setup

1. In GitHub Developer settings, create an OAuth App.
2. Homepage URL: `http://localhost:5173`
3. Authorization callback URL: `http://localhost:5173/login/oauth2/code/github`
4. Copy the client ID and create a client secret.
5. The backend requests `read:user` and `public_repo`. AskRepo only reads public repository metadata, branches, and file contents.
6. Set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `GITHUB_REDIRECT_URI` in the backend environment.

Vite proxies `/api`, `/oauth2`, and `/login/oauth2` to Spring Boot so the session cookie stays on `localhost:5173`.

## Environment variables

Copy `.env.example` as a reference. Spring Boot and the AI service read process environment variables; they do not automatically load a `.env` file.

### Backend (Spring Boot)

| Variable | Default / notes |
|---|---|
| `DB_URL` | Required. Example: `jdbc:mysql://localhost:3306/askrepo?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC` |
| `DB_USERNAME` | Required. Example: `askrepo_app` |
| `DB_PASSWORD` | Required |
| `GITHUB_CLIENT_ID` | Required |
| `GITHUB_CLIENT_SECRET` | Required |
| `GITHUB_REDIRECT_URI` | `http://localhost:5173/login/oauth2/code/github` |
| `FRONTEND_URL` | `http://localhost:5173` |
| `SESSION_COOKIE_SECURE` | `true` by default; set `false` for local HTTP |
| `AI_SERVICE_URL` | `http://localhost:8001` |
| `AI_SERVICE_API_KEY` | Must match the AI service key |
| `AI_SERVICE_CONNECT_TIMEOUT_SECONDS` | `3` |
| `AI_SERVICE_TIMEOUT_SECONDS` | `120` (ask) |
| `AI_SERVICE_SEARCH_TIMEOUT_SECONDS` | `30` |
| `AI_SERVICE_INDEX_TIMEOUT_SECONDS` | `300` (index) |
| `INDEX_MAX_FILES` | `500` |
| `INDEX_MAX_FILE_BYTES` | `262144` |
| `INDEX_MAX_TOTAL_BYTES` | `10485760` |
| `INDEX_MAX_TREE_ENTRIES` | `100000` |
| `INDEX_MAX_ACCESS_CHECK_PAGES` | `20` |
| `INDEX_MAX_ACTIVE_JOBS_PER_USER` | `2` |
| `INDEX_MAX_DURATION_SECONDS` | `600` |
| `INDEX_WORKER_CORE_POOL_SIZE` / `INDEX_WORKER_MAX_POOL_SIZE` | `1` / `2` |
| `INDEX_WORKER_QUEUE_CAPACITY` | `4` |

Vite server-only variable:

| Variable | Default | Notes |
|---|---|---|
| `ASKREPO_API_ORIGIN` | `http://localhost:8080` | Vite proxy target; not exposed to the browser |

### AI service (`ai-service`)

| Variable | Default / notes |
|---|---|
| `AI_SERVICE_API_KEY` | Required. Same value as backend |
| `OLLAMA_BASE_URL` | `http://localhost:11434`; must be a loopback address for Ollama |
| `AI_EMBEDDING_MODEL` | `nomic-embed-text` |
| `AI_CONTEXT_VERSION` | `path-symbol-v1` |
| `CHROMA_HOST` | `localhost`; must be a loopback address |
| `CHROMA_PORT` | `8000` |
| `AI_CHROMA_COLLECTION` | `askrepo-code-chunks-ai` |
| `AI_EMBEDDING_BATCH_SIZE` | `32` (allowed 1–128) |
| `INDEX_CHUNK_CHARS` | `1600` (allowed 256–10000) |
| `INDEX_CHUNK_OVERLAP_CHARS` | `200` (must be less than chunk chars) |
| `INDEX_MAX_FILES` | `500` |
| `INDEX_MAX_FILE_BYTES` | `262144` |
| `INDEX_MAX_TOTAL_BYTES` | `10485760` |
| `AI_CHAT_PROVIDER` | `ollama` (`ollama` or `gemini`) |
| `AI_CHAT_MODEL` | Empty by default. `/ask` needs a chat model tag |
| `GEMINI_API_KEY` | Empty; required only when provider is `gemini` |

`INDEX_MAX_*` values appear in both services: Spring enforces them while fetching files, and the AI service validates incoming batches with its own configured limits. Keep them aligned.

## Run every service

Start services in this order: MySQL, Ollama, Chroma, AI service, Spring Boot, Vite client.

### 1. Prepare MySQL

Run these commands once as a MySQL administrator. Use your own local password and do not commit it.

```sql
CREATE DATABASE IF NOT EXISTS askrepo
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS 'askrepo_app'@'localhost'
  IDENTIFIED BY 'replace-with-a-unique-local-password';

GRANT ALL PRIVILEGES ON askrepo.* TO 'askrepo_app'@'localhost';
```

Flyway runs `V1`, `V2`, and `V3` when Spring Boot starts. `V1` created `index_jobs` and `code_chunks`; `V3` drops `code_chunks` because chunks now live in Chroma. Do not edit old migrations.

PowerShell environment for the backend session:

```powershell
$env:DB_URL = 'jdbc:mysql://localhost:3306/askrepo?useSSL=false&allowPublicKeyRetrieval=true&serverTimezone=UTC'
$env:DB_USERNAME = 'askrepo_app'
$env:DB_PASSWORD = 'replace-with-a-unique-local-password'
```

**Tested?** MySQL port 3306 was reachable, but database creation, user creation, and backend startup against MySQL were not tested.

### 2. Start Ollama and download models

Install Ollama for Windows, then pull the embedding model:

```powershell
ollama pull nomic-embed-text
```

For repository Q&A, also pull a chat model and use its exact tag from `ollama list`:

```powershell
ollama pull <chat-model-tag>
ollama list
```

If Ollama is not already running as a service:

```powershell
ollama serve
```

**Tested?** Not tested. Ollama was not reachable during verification.

### 3. Start Chroma

With Docker Desktop running:

```powershell
docker run -d --name askrepo-chroma -p 8000:8000 -v askrepo_chroma:/data ghcr.io/chroma-core/chroma:1.0.0
```

After a restart, use:

```powershell
docker start askrepo-chroma
```

**Tested?** Not tested. Chroma was not reachable during verification.

### 4. Install and start the AI service

In a new terminal:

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

Check the health endpoint in another terminal:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
```

Expected response: `{"status":"ok","service":"askrepo-ai-service"}`.

**Tested?** Dependency install (`uv pip install`) and service start with `/health` were tested with a temporary key on port 8011. Indexing, search, and ask need Ollama and Chroma, which were not running.

### 5. Start Spring Boot

In a new PowerShell terminal, set the database and OAuth variables from above, plus the AI service settings:

```powershell
$env:GITHUB_CLIENT_ID = 'your-local-oauth-client-id'
$env:GITHUB_CLIENT_SECRET = 'your-local-oauth-client-secret'
$env:GITHUB_REDIRECT_URI = 'http://localhost:5173/login/oauth2/code/github'
$env:FRONTEND_URL = 'http://localhost:5173'
$env:SESSION_COOKIE_SECURE = 'false'
$env:AI_SERVICE_URL = 'http://localhost:8001'
$env:AI_SERVICE_API_KEY = 'replace-with-a-local-service-secret'

cd backend
.\mvnw.cmd spring-boot:run
```

The API listens at `http://localhost:8080`. Check:

```powershell
Invoke-RestMethod http://localhost:8080/api/health
```

Expected response: `{"status":"ok","service":"askrepo-api"}`.

**Tested?** `./mvnw test` passed. The running backend was not tested with a live MySQL database, OAuth credentials, Ollama, or Chroma.

### 6. Start the React client

In another terminal:

```powershell
cd client
npm ci
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api`, `/oauth2`, and `/login/oauth2` to `http://localhost:8080`.

**Tested?** `npm ci`, `npm test`, and `npm run build` passed. `npm run dev -- --host 127.0.0.1` returned HTTP 200. The full browser sign-in and indexing flow was not tested.

## Ollama (default) and Gemini (optional)

### Ollama (default)

- Embeddings always use Ollama. `AI_EMBEDDING_MODEL` defaults to `nomic-embed-text`.
- Chat also uses Ollama by default. Set `AI_CHAT_MODEL` to an installed chat-capable model tag. `nomic-embed-text` is for embeddings only and cannot answer questions.
- If `AI_CHAT_MODEL` is empty, `/ask` returns `503 LOCAL_CHAT_MODEL_NOT_CONFIGURED`.
- If Ollama or the model cannot be reached, `/ask` returns `503 LOCAL_CHAT_MODEL_UNAVAILABLE`.
- Ollama must use a loopback URL such as `http://localhost:11434` or `http://127.0.0.1:11434`.

### Gemini (optional chat provider)

Gemini is off by default. To enable it:

```powershell
$env:AI_CHAT_PROVIDER = 'gemini'
$env:AI_CHAT_MODEL = 'gemini-2.0-flash'
$env:GEMINI_API_KEY = 'your-gemini-key'
```

Important:

- **Gemini sends repository source text and questions to Google.** Enable it only when this is allowed for the code being indexed.
- The AI service fails startup when `AI_CHAT_PROVIDER=gemini` and `GEMINI_API_KEY` is empty.
- In the current code, only chat uses Gemini. Embeddings still use Ollama.
- Search still needs Ollama embeddings. Q&A needs Ollama embeddings and the configured chat provider.

## API overview

All public API routes are under `/api` except the OAuth routes. Cookie-authenticated unsafe requests (`POST`, `PUT`, `DELETE`) need the CSRF token from `GET /api/auth/csrf` in the returned header.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Process health: `{"status":"ok","service":"askrepo-api"}` |
| `GET` | `/api/auth/me` | Current GitHub profile or `{"authenticated":false,"user":null}` |
| `GET` | `/api/auth/csrf` | CSRF header name and token |
| `POST` | `/api/auth/logout` | Invalidate session (requires CSRF) |
| `GET` | `/oauth2/authorization/github` | Start GitHub OAuth |
| `GET` | `/login/oauth2/code/github` | OAuth callback |
| `GET` | `/api/repositories?page=0&size=30` | Paginated public repositories |
| `GET` | `/api/repositories/{repositoryId}/branches?page=0&size=50` | Paginated branches |
| `POST` | `/api/index-jobs` | Queue indexing: `{"githubRepositoryId":42,"branch":"main"}`; returns `202` |
| `GET` | `/api/index-jobs/{jobId}` | Job status for the owner |
| `GET` | `/api/repositories/{repositoryId}/index-status` | Latest job attempt and latest successful snapshot |
| `POST` | `/api/repositories/{repositoryId}/search` | Hybrid code search: `{"question":"...","limit":8}` |
| `POST` | `/api/repositories/{repositoryId}/ask` | Grounded answer: `{"question":"...","limit":6}` |

Request limits from the code:

- Search `question`: nonblank, max 1000 characters. `limit`: optional, 1–20, default 8.
- Ask `question`: nonblank, max 1000 characters. `limit`: optional, 1–8, default 6. Context is capped at 12,000 characters.
- Branch listing `size`: 1–100, default 50. Repository list `size`: 1–100, default 30.

Errors use `{"code":"...","message":"..."}`. GitHub rate limits may include a `Retry-After` header. Protected routes return `401` without a session.

### Internal AI service routes

These are not called by the browser. Spring calls them with `Authorization: Bearer <AI_SERVICE_API_KEY>`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Public process health |
| `POST` | `/index` | Chunk, embed, and upsert files for a scoped snapshot |
| `POST` | `/search` | Vector + BM25 search filtered by `userId`, `repositoryId`, `commitSha` |
| `POST` | `/ask` | Scoped retrieval plus LangChain structured answer generation |

## How to run tests

PowerShell commands:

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

Git Bash commands that were run during verification:

```bash
cd backend && ./mvnw -q test
cd ai-service && .venv/Scripts/python -m pytest -q
cd client && npm ci && npm test && npm run build
```

Verification results in this workspace:

- Backend: passed (exit 0).
- AI service: 30 tests passed.
- Client: 9 tests passed; production build succeeded.

Not tested during verification: MySQL database/user creation, starting Spring Boot against MySQL, Docker Chroma, Ollama model pulls and live inference, Gemini calls, and the full browser OAuth/index/search/ask flow.

## Troubleshooting

- **Sign-in does not complete.** Check `GITHUB_REDIRECT_URI` exactly matches the OAuth App callback (`http://localhost:5173/login/oauth2/code/github`) and use `localhost`, not a mix of `localhost` and `127.0.0.1`.
- **`401` on API calls.** The session is missing or expired. Sign in again.
- **`403` on logout or POST requests.** The CSRF token is stale. Reload the page to get a new token.
- **`429` with `Retry-After`.** GitHub rate limit was reached. Wait and retry.
- **`404 REPOSITORY_NOT_INDEXED` on search or ask.** There is no completed successful snapshot for this user and repository. Index a branch first.
- **`EMBEDDING_SERVICE_UNAVAILABLE` or `SEMANTIC_SEARCH_UNAVAILABLE`.** Check that the AI service is reachable from Spring, and that Ollama and Chroma are running. Check `AI_SERVICE_API_KEY` matches in both services.
- **`LOCAL_CHAT_MODEL_NOT_CONFIGURED`.** Set `AI_CHAT_MODEL` in the AI service terminal to an installed chat model.
- **`LOCAL_CHAT_MODEL_UNAVAILABLE`.** Check that the chat provider is running, the model tag exists, and `OLLAMA_BASE_URL` is a loopback address for Ollama.
- **Frontend shows API unreachable.** Start Spring Boot on port 8080, or set `ASKREPO_API_ORIGIN` before `npm run dev`.
- **Port 5173 is busy.** Vite uses `strictPort: true`; stop the other process or change the Vite port and OAuth callback together.
- **Index job fails with `SERVER_RESTARTED`.** A running job was interrupted by a backend restart. Start a new indexing job.
- **Database migration error.** Confirm the `askrepo` database exists and `DB_USERNAME` has privileges. Do not edit `V1`, `V2`, or `V3`; add a new migration instead.
- **Upgrading from an earlier project name.** Data names are now database `askrepo`, Chroma collection `askrepo-code-chunks-ai`, and vector IDs with prefix `askrepo-`. Old MySQL jobs and old Chroma records are not renamed automatically. Existing repositories must be indexed again into the new collection; migrate old job rows separately if you need their history.

## Known limitations

- Only public GitHub repositories are supported.
- OAuth sessions and tokens are held in memory in one Spring Boot process. Run one API instance unless shared session storage is added.
- Indexing workers and queues are in-process and single-instance. A backend restart fails running jobs with `SERVER_RESTARTED`.
- Summaries, interview questions, private repositories, and saved conversations are not implemented.
- Q&A is stateless; it does not save conversation history.
- Search and Q&A use only the authenticated user's latest successful snapshot for a repository.
- Indexing is bounded by file, byte, tree, time, and worker limits. Large repositories may be rejected or partially skipped by path/content filters.
- Secret detection is heuristic and can miss credentials. Indexed source text is stored in Chroma; protect the Chroma volume, MySQL, logs, and backups.
- Chroma collection dimensions must match the embedding model. If you change `AI_EMBEDDING_MODEL` to a model with a different dimension, use a new `AI_CHROMA_COLLECTION` and re-index.
- Gemini is optional and sends repository text to Google. Embeddings still require Ollama in the current code.
- Chroma persistence, backups, retention, and deletion of old snapshots are not automated.
