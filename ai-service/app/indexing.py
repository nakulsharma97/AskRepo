from __future__ import annotations

import hashlib
import logging

from .config import ConfigError, Settings
from .embedding_text import build as build_embedding_text
from .chunker import chunk as chunk_code
from .errors import ApiError
from .schemas import FileInput, IndexRequest, IndexResponse, IndexedChunk

logger = logging.getLogger(__name__)


def vector_id(
    user_id: str,
    repository_id: int,
    branch: str,
    commit_sha: str,
    file_path: str,
    chunk_index: int,
    line_start: int,
    line_end: int,
    content_sha256: str,
) -> str:
    identity = "\u0000".join([
        user_id,
        str(repository_id),
        branch,
        commit_sha,
        file_path,
        str(chunk_index),
        str(line_start),
        str(line_end),
        content_sha256,
    ])
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"askrepo-{digest}"


class IndexingService:
    def __init__(self, settings: Settings, embedder, vector_store) -> None:
        self.settings = settings
        self.embedder = embedder
        self.vector_store = vector_store

    def index(self, request: IndexRequest) -> IndexResponse:
        settings = self.settings
        if request.embeddingModel is not None and request.embeddingModel != settings.embedding_model:
            raise ApiError(400, "MODEL_MISMATCH", "Requested embedding model is not configured.")
        if request.contextVersion is not None and request.contextVersion != settings.context_version:
            raise ApiError(400, "CONTEXT_VERSION_MISMATCH", "Requested context version is not supported.")

        self._check_limits(request.files)

        indexed: list[IndexedChunk] = []
        ids: list[str] = []
        documents: list[str] = []
        metadata_files: list[str] = []
        metadatas: list[dict[str, object]] = []

        for file in request.files:
            for code_chunk in chunk_code(file.content, settings.chunk_chars, settings.chunk_overlap_chars):
                chunk_id = vector_id(
                    request.userId,
                    request.repositoryId,
                    request.branch,
                    request.commitSha,
                    file.filePath,
                    code_chunk.index,
                    code_chunk.line_start,
                    code_chunk.line_end,
                    code_chunk.sha256,
                )
                ids.append(chunk_id)
                documents.append(code_chunk.content)
                metadata_files.append(file.filePath)
                metadatas.append({
                    "githubUserId": request.userId,
                    "repositoryId": str(request.repositoryId),
                    "branch": request.branch,
                    "commitSha": request.commitSha,
                    "filePath": file.filePath,
                    "lineStart": code_chunk.line_start,
                    "lineEnd": code_chunk.line_end,
                    "blobSha": file.blobSha,
                    "contentSha256": code_chunk.sha256,
                    "chunkIndex": code_chunk.index,
                })
                indexed.append(IndexedChunk(
                    id=chunk_id,
                    filePath=file.filePath,
                    blobSha=file.blobSha,
                    chunkIndex=code_chunk.index,
                    lineStart=code_chunk.line_start,
                    lineEnd=code_chunk.line_end,
                    contentSha256=code_chunk.sha256,
                ))

        batch_size = settings.embedding_batch_size
        batches: list[tuple[int, int, list[list[float]]]] = []
        for start in range(0, len(ids), batch_size):
            end = start + batch_size
            batch_files = metadata_files[start:end]
            batch_embedding_texts = [
                build_embedding_text(file_path, content)
                for file_path, content in zip(batch_files, documents[start:end])
            ]
            embeddings = self.embedder.embed_batch(batch_embedding_texts)
            batches.append((start, end, embeddings))

        scope = {
            "$and": [
                {"githubUserId": request.userId},
                {"repositoryId": str(request.repositoryId)},
                {"branch": request.branch},
                {"commitSha": request.commitSha},
            ]
        }
        existing = self.vector_store.existing_ids(ids)
        previous_chunks = self.vector_store.get_where(scope, include_embeddings=True)
        obsolete = [chunk["id"] for chunk in previous_chunks if chunk["id"] not in ids]
        written: set[str] = set()
        current_batch: list[str] = []
        try:
            for start, end, embeddings in batches:
                current_batch = ids[start:end]
                self.vector_store.upsert(
                    ids=ids[start:end],
                    embeddings=embeddings,
                    documents=documents[start:end],
                    metadatas=metadatas[start:end],
                )
                written.update(item_id for item_id in current_batch if item_id not in existing)
            self.vector_store.delete(obsolete)
        except Exception:
            try:
                partially_written = self.vector_store.existing_ids(current_batch)
                written.update(partially_written.difference(existing))
            except Exception:
                logger.exception("Could not determine whether the failed indexing batch wrote vectors.")
            if previous_chunks:
                try:
                    self.vector_store.upsert(
                        ids=[chunk["id"] for chunk in previous_chunks],
                        embeddings=[chunk["embedding"] for chunk in previous_chunks],
                        documents=[chunk["document"] for chunk in previous_chunks],
                        metadatas=[chunk["metadata"] for chunk in previous_chunks],
                    )
                except Exception:
                    logger.exception("Could not restore the previous index snapshot.")
            if written:
                try:
                    self.vector_store.delete(list(written))
                except Exception:
                    logger.exception("Could not roll back vectors written by the failed indexing request.")
            raise

        return IndexResponse(
            indexedModel=f"{settings.embedding_model}+{settings.context_version}",
            embeddingModel=settings.embedding_model,
            contextVersion=settings.context_version,
            chunkCount=len(indexed),
            chunks=indexed,
        )

    def _check_limits(self, files: list[FileInput]) -> None:
        settings = self.settings
        if len(files) > settings.max_files:
            raise ApiError(400, "BATCH_TOO_LARGE", "Too many files in one request.")
        total_bytes = 0
        for file in files:
            size = len(file.content.encode("utf-8"))
            if size > settings.max_file_bytes:
                raise ApiError(413, "PAYLOAD_TOO_LARGE", "A file exceeds the size limit.")
            total_bytes += size
        if total_bytes > settings.max_total_bytes:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "The request content exceeds the size limit.")
