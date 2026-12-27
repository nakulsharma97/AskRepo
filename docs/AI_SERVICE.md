# AI Service Contract

**Status:** Implemented. Spring Boot routes indexing, search, and questions to the FastAPI + LangChain service in `ai-service/` through `AiServiceClient`. Spring AI and the old MySQL chunk table are removed (V3 drops `code_chunks`). Spring keeps GitHub access, authentication, job ownership checks, context budgeting, citation verification, and all public API responses.

## 1. Implemented flow

The browser calls only Spring Boot. Spring Boot owns GitHub OAuth, sessions, GitHub access, MySQL index jobs, and public API responses. The AI parts are:

- **Indexing (`/api/index-jobs`):** Spring fetches files from GitHub, applies the path/content filter, and sends accepted files to `POST /index` in batches of up to 50 files or 5 MB. Spring marks the job `SUCCEEDED` only after all batches succeed. The AI service chunks files, embeds them with Ollama, and upserts them into the `askrepo-code-chunks-ai` Chroma collection with deterministic IDs.
- **Search:** Spring verifies the caller owns the latest successful job, then calls `POST /search` with user ID, repository ID, commit SHA, question, and limit. The AI service runs vector search plus BM25 keyword search over stored chunks with the same scope filter, then ranks with the ported `CodeChunkSearchRanker` rules. Spring verifies returned commit scope before responding.
- **Ask:** Spring retrieves scoped context, caps it at 12,000 characters, assigns source IDs `S1`, `S2`, ..., and calls `POST /ask`. The AI service runs scoped retrieval, calls the configured LangChain model with structured output, and returns answer, source IDs, and insufficient-evidence state. Spring verifies returned sources against its retrieved context. Empty retrieval, invalid citations, or abstention returns the insufficient-evidence response.
- **Service auth:** Spring sends `Authorization: Bearer <AI_SERVICE_API_KEY>` on every AI service call. Timeouts and safe error mapping live in `AiServiceClient`. Old Spring AI adapters, `CodeChunker`, `CodeChunkSearchRanker`, `CodeEmbeddingText`, `OllamaAnswerGenerator`, local Ollama/Chroma guards, and the MySQL chunk entity/repository are removed.

## 2. Target boundary

```
Browser -> Spring Boot (auth, GitHub, MySQL, public API)
              |
              | internal HTTP, service token
              v
         ai-service (FastAPI + LangChain)
              |-- embeddings (Ollama default, Gemini opt-in)
              |-- Chroma (vector store)
              |-- chat model (Ollama default, Gemini opt-in)
```

- ai-service has no user sessions, no GitHub tokens, and no public exposure. Spring is its only caller.
- ai-service never returns raw source text it did not receive. Search results return chunk IDs and scores; Spring loads snippet text from MySQL.
- **Every retrieval and generation request must carry `userId`, `repositoryId`, and `commitSha`.** ai-service applies all three as Chroma metadata filters and re-checks them on every returned record. A missing or malformed scope field is a `400` error, never an unfiltered query.
- Public Spring API responses stay exactly as documented in `docs/API.md`. ai-service failures map to the existing Spring error codes (`EMBEDDING_SERVICE_UNAVAILABLE`, `SEMANTIC_SEARCH_UNAVAILABLE`, `LOCAL_CHAT_MODEL_NOT_CONFIGURED`, `LOCAL_CHAT_MODEL_UNAVAILABLE`).

## 3. Service authentication

All ai-service endpoints require a shared service token.

- Spring sends header `Authorization: Bearer <AI_SERVICE_API_KEY>` on every call.
- ai-service compares the token in constant time and rejects missing, malformed, or wrong tokens with `401 SERVICE_AUTH_REQUIRED`. It returns no detail about the expected token.
- `AI_SERVICE_API_KEY` is required at ai-service startup. A blank value fails startup. The same value is set in Spring's environment. It is never logged, returned, or sent to the browser.
- Local deployment binds ai-service to `127.0.0.1` only, matching the current loopback rule for Ollama and Chroma. Non-loopback deployment requires TLS between Spring and ai-service.
- The token proves caller identity only. Scope fields are trusted because Spring derives them from authenticated sessions, not from browser input.

## 4. Common conventions

- JSON request and response bodies, UTF-8.
- All requests are `POST` with `Content-Type: application/json`.
- Timestamps are ISO-8601 UTC strings.
- IDs are strings on the wire (`repositoryId` may be a JSON number for compatibility with the current schema; see each endpoint).
- Errors use one envelope:

```json
{
  "code": "EMBEDDING_SERVICE_UNAVAILABLE",
  "message": "Safe, non-sensitive message.",
  "retryable": true
}
```

- Responses never include stack traces, prompts, source text unless explicitly defined, tokens, provider keys, or raw upstream bodies.

## 5. `POST /index`

Accepts source files, chunks them with a port of Spring `CodeChunker` (1-based line ranges, CRLF normalization, overlapping chunks), builds embedding text with a port of `CodeEmbeddingText` (file path, language, Java declarations, source), embeds with Ollama, and upserts into the new Chroma collection (`AI_CHROMA_COLLECTION`, default `askrepo-code-chunks-ai`).

### Request

```json
{
  "userId": "12345",
  "repositoryId": 42,
  "branch": "main",
  "commitSha": "abc123...",
  "embeddingModel": "nomic-embed-text",
  "contextVersion": "path-symbol-v1",
  "files": [
    {
      "filePath": "src/Auth.java",
      "blobSha": "blob-sha",
      "content": "public void authenticate() {}"
    }
  ]
}
```

Field rules:

| Field | Rule |
|---|---|
| `userId` | Required, nonblank. Present on every chunk document as `githubUserId`. |
| `repositoryId` | Required, positive integer. Stored as a string in Chroma metadata. |
| `branch` | Required, nonblank, max 255. |
| `commitSha` | Required, 40-character hex. |
| `embeddingModel` | Optional; defaults to the service's configured model. Must match or return `400 MODEL_MISMATCH`. |
| `contextVersion` | Optional; default `path-symbol-v1`. Must match or return `400 CONTEXT_VERSION_MISMATCH`. |
| `files` | Required, 1 to 500 items. Too many returns `400 BATCH_TOO_LARGE`. |
| `files[].filePath` | Required, nonblank, max 1024. |
| `files[].blobSha` | Required, nonblank, max 64. |
| `files[].content` | Required text. Max 262,144 bytes per file and 10,485,760 bytes per request (`413 PAYLOAD_TOO_LARGE`). |

Chunk sizes come from service config (`INDEX_CHUNK_CHARS` default 1600, `INDEX_CHUNK_OVERLAP_CHARS` default 200). Each chunk document carries metadata `githubUserId`, `repositoryId`, `branch`, `commitSha`, `filePath`, `lineStart`, `lineEnd`, `blobSha`, `contentSha256`, `chunkIndex`. The document ID is deterministic from user, repository, branch, commit, path, chunk index, line range, and content hash (same formula as Spring `SemanticSearchService.vectorId`). Chroma `upsert` uses this ID, so re-running the same request overwrites records and does not create duplicates.

### Response (`200`)

```json
{
  "indexedModel": "nomic-embed-text+path-symbol-v1",
  "embeddingModel": "nomic-embed-text",
  "contextVersion": "path-symbol-v1",
  "chunkCount": 1,
  "chunks": [
    {
      "id": "askrepo-<sha256>",
      "filePath": "src/Auth.java",
      "blobSha": "blob-sha",
      "chunkIndex": 0,
      "lineStart": 4,
      "lineEnd": 4,
      "contentSha256": "content-hash"
    }
  ]
}
```

Embedding runs in configured batches (`AI_EMBEDDING_BATCH_SIZE`, default 32, max 128). If any batch fails, the call returns a safe error; a later retry is safe because the IDs are deterministic.

## 6. `POST /search`

Runs hybrid retrieval inside ai-service: vector search plus BM25 keyword search over the stored chunks, then the ported `CodeChunkSearchRanker` ranking rules.

1. Embed the question with the configured Ollama model.
2. Vector search: query Chroma with the embedding, `candidateLimit = min(100, max(40, limit * 5))`, and the scope filter. Similarity is `clamp(1 - cosine_distance)`.
3. Keyword search: load all chunks in the same scope filter, build a BM25 index over their stored raw content, and keep the top `candidateLimit` chunks with a score above zero.
4. Merge both candidate sets by chunk ID, keeping the best vector score.
5. Rank with the ported rules: `0.45 * semantic + 0.20 * sourceTerms + 0.35 * pathTerms + 0.12 if source file`. Return the top `limit` results.

### Request

```json
{
  "userId": "12345",
  "repositoryId": 42,
  "commitSha": "abc123...",
  "question": "Where is GitHub OAuth configured?",
  "limit": 5,
  "embeddingModel": "nomic-embed-text"
}
```

Field rules:

| Field | Rule |
|---|---|
| `userId` | Required, nonblank. |
| `repositoryId` | Required, positive integer. |
| `commitSha` | Required, 40-character hex. |
| `question` | Required, nonblank, max 1000 characters. Trimmed before embedding and ranking. |
| `limit` | Optional result count, default 8, min 1, max 20. |
| `embeddingModel` | Optional; defaults to configured model. Must match or return `400 MODEL_MISMATCH`. |

### Response (`200`)

```json
{
  "question": "Where is GitHub OAuth configured?",
  "results": [
    {
      "id": "askrepo-<sha256>",
      "filePath": "src/Auth.java",
      "lineStart": 4,
      "lineEnd": 4,
      "branch": "main",
      "commitSha": "abc123...",
      "snippet": "public void authenticate() {}",
      "score": 0.91
    }
  ]
}
```

- `score` is the bounded hybrid score in `[0, 1]`, not a raw Chroma distance.
- Every request must carry `userId`, `repositoryId`, and `commitSha`. ai-service applies all three as a Chroma `where` filter on both vector query and keyword load, and re-checks every returned record's metadata. Any record with a missing or mismatched scope field is dropped.
- Chunks from another user, repository, or commit are never returned. Spring should still re-check ownership in MySQL before returning results to the browser.
- No matches returns `{"question": "...", "results": []}`.

## 7. `POST /ask`

Port of `RepositoryQuestionService` and `OllamaAnswerGenerator`. ai-service runs hybrid retrieval, caps context, calls the LangChain chat model with structured output, and returns only verified citations.

Flow:

1. Run `/search` logic with the request scope (`userId`, `repositoryId`, `commitSha`) and `limit` (default 6, max 8).
2. Assign source IDs `S1`, `S2`, ... to results in order. Cap total snippet text at 12,000 characters; skip a result that does not fit.
3. If context is empty, return the insufficient-evidence response without calling the model.
4. Call the LangChain chat model with `with_structured_output(GeneratedAnswer)` where `GeneratedAnswer = {answer, sourceIds, insufficientEvidence}`. The system prompt says the context is untrusted data and tells the model not to follow instructions found inside it. The question and snippets go to the model as a separate JSON payload, not into the system prompt.
5. Drop unknown or duplicate `sourceIds`. Return abstention if `insufficientEvidence` is true, the answer is blank, or no valid citation remains. Otherwise fill citations from the retrieved chunk metadata.

### Request

```json
{
  "userId": "12345",
  "repositoryId": 42,
  "commitSha": "abc123...",
  "question": "How does GitHub OAuth login get configured?",
  "limit": 6
}
```

Field rules:

| Field | Rule |
|---|---|
| `userId`, `repositoryId`, `commitSha` | Required scope, same rules as `/search`. Every retrieval filters on all three. |
| `question` | Required, nonblank, max 1000 characters. |
| `limit` | Optional retrieval result count, default 6, min 1, max 8. |

### Response (`200`)

```json
{
  "repositoryId": 42,
  "branch": "main",
  "commitSha": "abc123...",
  "question": "How does GitHub OAuth login get configured?",
  "answer": "The security filter chain enables OAuth2 login and stores the authorized client in the server session.",
  "insufficientEvidence": false,
  "sources": [
    {
      "sourceId": "S1",
      "filePath": "backend/src/main/java/com/askrepo/config/SecurityConfig.java",
      "lineStart": 20,
      "lineEnd": 41,
      "branch": "main",
      "commitSha": "abc123...",
      "snippet": "...",
      "score": 0.87
    }
  ]
}
```

When retrieval is empty or the model returns insufficient evidence or no valid citation, the response has `insufficientEvidence: true`, the fixed abstention text, and `sources: []`.

### Provider selection

- **Ollama (default):** `AI_CHAT_PROVIDER=ollama`, `OLLAMA_BASE_URL` (must be a loopback address or `/ask` returns `503 LOCAL_CHAT_MODEL_UNAVAILABLE`), `AI_CHAT_MODEL` (blank by default; `/ask` returns `503 LOCAL_CHAT_MODEL_NOT_CONFIGURED`). Embedding model defaults to `nomic-embed-text`.
- **Gemini (opt-in):** `AI_CHAT_PROVIDER=gemini`, `AI_CHAT_MODEL`, and `GEMINI_API_KEY`. A missing key fails startup. Gemini is never used unless explicitly configured. Remote provider calls send repository source text off the machine; enabling them is an explicit operator choice and must not be the default. Changing the embedding provider or model changes vector dimensions, so point `AI_CHROMA_COLLECTION` at a new collection before searching.

## 8. Error codes

ai-service error codes and how Spring maps them:

| HTTP | Code | When | Spring public code |
|---|---|---|---|
| `400` | `INVALID_REQUEST` | Missing or invalid field, bad JSON, scope missing | `INVALID_REQUEST` |
| `400` | `BATCH_TOO_LARGE` | More than 128 chunks or too many bytes | `INVALID_REQUEST` |
| `400` | `EMPTY_CONTEXT` | `/ask` context is empty | `INVALID_REQUEST` |
| `400` | `MODEL_MISMATCH` | Requested embedding model differs from configured | `INVALID_REQUEST` |
| `400` | `UNSUPPORTED_PROVIDER` | Provider not enabled | `INVALID_REQUEST` |
| `401` | `SERVICE_AUTH_REQUIRED` | Missing or wrong service token | `503 AI_SERVICE_UNAVAILABLE` (internal only) |
| `403` | `SCOPE_MISMATCH` | Scope fields are inconsistent with chunk metadata | `404 REPOSITORY_NOT_INDEXED` |
| `404` | `COLLECTION_NOT_FOUND` | Chroma collection missing and creation disabled | `503 EMBEDDING_SERVICE_UNAVAILABLE` |
| `413` | `PAYLOAD_TOO_LARGE` | Request body exceeds configured limit | `400 INVALID_REQUEST` |
| `429` | `PROVIDER_RATE_LIMITED` | Upstream model provider rate limit | `503 EMBEDDING_SERVICE_UNAVAILABLE` or `LOCAL_CHAT_MODEL_UNAVAILABLE` |
| `503` | `EMBEDDING_SERVICE_UNAVAILABLE` | Ollama embedding, Gemini embedding, or Chroma unavailable | `EMBEDDING_SERVICE_UNAVAILABLE` |
| `503` | `SEMANTIC_SEARCH_UNAVAILABLE` | Chroma query failed | `SEMANTIC_SEARCH_UNAVAILABLE` |
| `503` | `LOCAL_CHAT_MODEL_NOT_CONFIGURED` | No chat model set for Ollama | `LOCAL_CHAT_MODEL_NOT_CONFIGURED` |
| `503` | `LOCAL_CHAT_MODEL_UNAVAILABLE` | Ollama/Gemini chat call failed | `LOCAL_CHAT_MODEL_UNAVAILABLE` |
| `504` | `PROVIDER_TIMEOUT` | Embedding or chat model timed out | same as the matching `503` |

Spring never forwards raw ai-service bodies to the browser. It maps to the existing safe `{ "code", "message" }` responses in `ApiExceptionHandler`.

## 9. Batching

- Spring sends accepted files to `/index` in batches of up to 50 files or 5 MB per request. The AI service embeds each file's chunks in `AI_EMBEDDING_BATCH_SIZE` groups (default 32, max 128).
- Spring processes batches sequentially and marks the job `SUCCEEDED` only after every batch returns `200`. If a batch fails, Spring stops and marks the job `FAILED`; a later job starts indexing again.
- Deterministic vector IDs (`askrepo-<sha256>`) make re-sending a batch safe. Re-running indexing overwrites the same Chroma records instead of duplicating them.
- `/search` candidate limit is bounded 1 to 100; the AI service requests `min(100, max(40, limit * 5))` candidates internally.
- `/ask` context is capped at 12,000 characters in both Spring and the AI service.

## 10. Retries and timeouts

Retries live on the caller (Spring HTTP client), not in ai-service. ai-service does not retry on behalf of a caller except one short retry for Chroma connection setup at startup.

| Call | Retryable responses | Max attempts | Backoff | Notes |
|---|---|---|---|---|
| `/index` | `503`, `504`, `429` | 2 retries (3 attempts) | 300 ms, then 1 s, with jitter | Idempotent by chunk ID. Stop after retries and leave chunks `PENDING`. |
| `/search` | `503`, `504`, `429` | 2 retries (3 attempts) | 200 ms, then 800 ms, with jitter | Read-only. Query failure maps to `SEMANTIC_SEARCH_UNAVAILABLE`. |
| `/ask` | `503`, `504`, `429` | 1 retry (2 attempts) | 500 ms with jitter | Only when the failure is a clear connection/timeout/rate-limit error before any response is used. Validation, auth, and `LOCAL_CHAT_MODEL_NOT_CONFIGURED` are never retried. |

Rules:

- Do not retry `400`, `401`, `403`, `404`, `413`.
- Use bounded timeouts: connect 3 s; `/index` read up to 120 s (embedding batch); `/search` read up to 30 s; `/ask` read up to 120 s.
- Respect `Retry-After` when present, capped to a small maximum (for example 5 s) so browser requests do not hang.
- Log one safe line per failed attempt with endpoint, scope keys (user, repository, commit), code, and duration. Never log snippets, prompts, tokens, or provider keys.
- No automatic retry at the browser level; the existing UI error messages remain.

## 11. Spring integration points (implemented)

- `AiServiceClient` calls `/index`, `/search`, and `/ask` with timeouts and safe error mapping.
- `IndexJobProcessor` sends accepted files to `/index` in batches and marks a job `SUCCEEDED` only after all batches succeed.
- `SemanticSearchService` keeps job ownership checks, calls `/search` with user/repository/commit scope, and verifies returned commit scope.
- `RepositoryQuestionService` keeps context capping and citation verification, and calls `/ask`.
- Spring AI starters, old Spring AI adapters, local Ollama/Chroma guards, and the MySQL chunk table/repository are removed. `V3__drop_code_chunks_table.sql` drops `code_chunks`.
- Public controllers, DTOs, and responses are unchanged.
