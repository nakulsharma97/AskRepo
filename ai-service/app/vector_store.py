from __future__ import annotations

from typing import Any, Protocol

from .config import is_loopback_host
from .errors import ApiError


class VectorStore(Protocol):
    def upsert(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None: ...

    def query(self, embedding: list[float], where: dict, limit: int) -> list[dict[str, Any]]: ...

    def get_where(
        self, where: dict, limit: int | None = None, include_embeddings: bool = False,
    ) -> list[dict[str, Any]]: ...

    def existing_ids(self, ids: list[str]) -> set[str]: ...

    def delete(self, ids: list[str]) -> None: ...


class ChromaVectorStore:
    def __init__(self, host: str, port: int, collection_name: str) -> None:
        self.host = host.removeprefix("http://").removeprefix("https://").rstrip("/")
        self.port = port
        self.collection_name = collection_name
        self._collection: Any = None

    def _get_collection(self) -> Any:
        if self._collection is not None:
            return self._collection
        if not is_loopback_host(self.host):
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "The local vector store endpoint must be a loopback address.",
            )
        try:
            import chromadb

            client = chromadb.HttpClient(host=self.host, port=self.port)
            self._collection = client.get_or_create_collection(
                name=self.collection_name,
                embedding_function=None,
                metadata={"hnsw:space": "cosine"},
            )
            return self._collection
        except Exception as exc:
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "Vector store is unavailable.", True,
            ) from exc

    def upsert(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        if not ids:
            return
        collection = self._get_collection()
        try:
            collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=metadatas,
            )
        except Exception as exc:
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "Vector store is unavailable.", True,
            ) from exc

    def query(self, embedding: list[float], where: dict, limit: int) -> list[dict[str, Any]]:
        collection = self._get_collection()
        try:
            result = collection.query(
                query_embeddings=[embedding],
                n_results=limit,
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:
            raise ApiError(
                503, "SEMANTIC_SEARCH_UNAVAILABLE",
                "Semantic search is unavailable.", True,
            ) from exc
        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        hits: list[dict[str, Any]] = []
        for index, item_id in enumerate(ids):
            hits.append({
                "id": item_id,
                "document": documents[index] if index < len(documents) else "",
                "metadata": metadatas[index] if index < len(metadatas) else {},
                "distance": distances[index] if index < len(distances) else 1.0,
            })
        return hits

    def existing_ids(self, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        collection = self._get_collection()
        try:
            result = collection.get(ids=ids, include=["metadatas"])
        except Exception as exc:
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "Vector store is unavailable.", True,
            ) from exc
        return set(result.get("ids") or [])

    def delete(self, ids: list[str]) -> None:
        if not ids:
            return
        collection = self._get_collection()
        try:
            collection.delete(ids=ids)
        except Exception as exc:
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "Vector store is unavailable.", True,
            ) from exc

    def get_where(
        self, where: dict, limit: int | None = None, include_embeddings: bool = False,
    ) -> list[dict[str, Any]]:
        collection = self._get_collection()
        try:
            include = ["documents", "metadatas"]
            if include_embeddings:
                include.append("embeddings")
            kwargs: dict[str, Any] = {"where": where, "include": include}
            if limit is not None:
                kwargs["limit"] = limit
            result = collection.get(**kwargs)
        except Exception as exc:
            raise ApiError(
                503, "SEMANTIC_SEARCH_UNAVAILABLE",
                "Semantic search is unavailable.", True,
            ) from exc
        ids = result.get("ids") or []
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []
        vectors = result.get("embeddings")
        records = []
        for index, item_id in enumerate(ids):
            record = {
                "id": item_id,
                "document": documents[index] if index < len(documents) else "",
                "metadata": metadatas[index] if index < len(metadatas) else {},
            }
            if include_embeddings and vectors is not None and index < len(vectors):
                vector = vectors[index]
                record["embedding"] = vector.tolist() if hasattr(vector, "tolist") else vector
            records.append(record)
        return records
