# RepoMind AI service

FastAPI service for embedding and storing repository code chunks.

## Setup

```bash
cd ai-service
uv venv .venv
uv pip install -r requirements.txt
```

Set `AI_SERVICE_API_KEY` and start the service on loopback:

```bash
set AI_SERVICE_API_KEY=replace-with-local-secret
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001
```

## Endpoints

- `GET /health` is public and returns `{"status":"ok","service":"repomind-ai-service"}`.
- `POST /index` requires `Authorization: Bearer <AI_SERVICE_API_KEY>`. It chunks each
  file with 1-based line ranges, adds path/language/declaration context, embeds the
  chunks with Ollama, and upserts them into the configured Chroma collection.
  Deterministic IDs make repeated calls idempotent.
- `POST /search` requires the service token. It runs hybrid vector and BM25 retrieval
  scoped by user, repository, and commit, then applies the ported ranking rules.
- `POST /ask` requires the service token. It retrieves scoped context (12,000 character
  cap), calls the configured LangChain chat model with structured output, and returns
  verified citations or an insufficient-evidence response.

## Configuration

| Variable | Default |
|---|---|
| `AI_SERVICE_API_KEY` | required |
| `OLLAMA_BASE_URL` | `http://localhost:11434` |
| `AI_EMBEDDING_MODEL` | `nomic-embed-text` |
| `AI_CONTEXT_VERSION` | `path-symbol-v1` |
| `CHROMA_HOST` | `localhost` |
| `CHROMA_PORT` | `8000` |
| `AI_CHROMA_COLLECTION` | `repomind-code-chunks-ai` |
| `AI_EMBEDDING_BATCH_SIZE` | `32` |
| `INDEX_CHUNK_CHARS` | `1600` |
| `INDEX_CHUNK_OVERLAP_CHARS` | `200` |
| `AI_CHAT_PROVIDER` | `ollama` (`ollama` or `gemini`) |
| `AI_CHAT_MODEL` | empty (required for `/ask`) |
| `GEMINI_API_KEY` | empty (required when provider is `gemini`) |

## Tests

```bash
cd ai-service
uv run pytest
```
