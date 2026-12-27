# Database Design

**Status:** MySQL stores indexing jobs and snapshot metadata only. Source chunks and vectors live in the AI service's Chroma collection. Flyway applies versioned migrations at startup; Hibernate `ddl-auto` is `none`. GitHub profiles, repository catalogs, OAuth clients/tokens, conversations, and embeddings are not stored in MySQL.

## Implemented entity relationship

```mermaid
erDiagram
  INDEX_JOB {
    char id PK
    varchar github_user_id
    bigint github_repository_id
    varchar repository_full_name
    varchar branch_name
    char commit_sha
    varchar status
    int files_seen
    int files_indexed
    int files_skipped
    int chunks_written
    bigint indexed_bytes
    varchar error_code
    timestamp created_at
    timestamp started_at
    timestamp finished_at
  }
```

Migrations under `backend/src/main/resources/db/migration/`:

- `V1__create_indexing_tables.sql` creates `index_jobs` and `code_chunks`.
- `V2__add_semantic_embedding_state.sql` adds chunk embedding bookkeeping.
- `V3__drop_code_chunks_table.sql` drops `code_chunks` because chunks now live in Chroma.

`index_jobs.id` is a UUID string. GitHub user and repository IDs are copied from the authenticated identity and verified GitHub response. Job lookup always uses both job ID and GitHub user ID, so knowing another user's job UUID is not sufficient to read it.

## Job lifecycle

- A job pins the selected branch to a commit SHA before it is queued. Status values are `QUEUED`, `RUNNING`, `SUCCEEDED`, and `FAILED`.
- Files are filtered in Spring and sent to the AI service in bounded batches. The AI service chunks, embeds, and stores them in Chroma with deterministic IDs.
- The job is marked `SUCCEEDED` only after every AI service batch succeeds. `chunks_written` comes from AI service chunk counts. A failure records a safe error code and counters; no successful snapshot is created.
- Startup recovery marks prior `QUEUED` and `RUNNING` jobs `FAILED` with `SERVER_RESTARTED`. Retry creates a new job.
- Search and ask require the caller's latest successful job. Spring passes the owned snapshot's user, repository, and commit scope to the AI service and verifies returned commit scope.
- Chroma documents store chunk content, embeddings, and metadata for user, repository, branch, commit, path, line range, blob SHA, chunk index, and content hash. Embedding input includes path, language, detected Java declarations, and source. Chroma persists separately from MySQL backups.
- GitHub calls happen outside database transactions. No access token is stored.

## Indexes and ownership

`index_jobs` has `(github_user_id, created_at)` and `status` indexes. Ownership is enforced by querying `(id, github_user_id)` at the service boundary; job IDs are not authorization. Chroma metadata filters by user, repository, and commit supplement relational checks and do not replace them. Chroma stores source text, so access and retention controls matter.

## Configured resource limits

Default per-job limits are 500 eligible files, 256 KiB per file, 10 MiB total eligible source bytes, 100,000 Git tree entries, 10-minute processing time, 1–2 worker threads, and a queue of four jobs. Configuration is supplied through `INDEX_*` environment variables and validated by the application. Chunk size and overlap are configured in the AI service. This initial in-process executor is intended for a single API instance.

## Planned future schema

Later milestones may add local users, repository connections, conversations, messages, and citations. Those tables are absent today: the app uses the GitHub numeric user ID as job owner and stores repository identity as metadata. If a local `APP_USER` table is introduced, migrate ownership with explicit foreign keys and keep GitHub tokens in server-side authorized-client storage or an encrypted credential service. Do not add plaintext token columns.
