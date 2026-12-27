from __future__ import annotations

from typing import Protocol

import httpx

from .config import is_loopback_url
from .errors import ApiError


class Embedder(Protocol):
    def embed_batch(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbeddings:
    def __init__(self, base_url: str, model: str, timeout_seconds: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not is_loopback_url(self.base_url):
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "The local embedding endpoint must be a loopback address.",
            )
        url = f"{self.base_url}/api/embed"
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(url, json={"model": self.model, "input": texts})
        except httpx.TimeoutException as exc:
            raise ApiError(504, "PROVIDER_TIMEOUT", "Embedding provider timed out.", True) from exc
        except httpx.HTTPError as exc:
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "Local embedding service is unavailable.", True,
            ) from exc

        if response.status_code == 429:
            raise ApiError(429, "PROVIDER_RATE_LIMITED", "Embedding provider rate limit reached.", True)
        if response.status_code >= 400:
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "Local embedding service is unavailable.", True,
            )
        try:
            embeddings = response.json().get("embeddings")
            if not isinstance(embeddings, list) or len(embeddings) != len(texts):
                raise ValueError("embedding count mismatch")
            vectors = [[float(value) for value in vector] for vector in embeddings]
            if any(not vector for vector in vectors):
                raise ValueError("empty embedding")
            return vectors
        except (ValueError, TypeError) as exc:
            raise ApiError(
                503, "EMBEDDING_SERVICE_UNAVAILABLE",
                "Local embedding service returned an invalid response.", True,
            ) from exc
