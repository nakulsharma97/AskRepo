from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse

MAX_EMBEDDING_BATCH_SIZE = 128
MAX_FILES_PER_REQUEST = 500
MAX_FILE_BYTES = 262_144
MAX_TOTAL_BYTES = 10_485_760


_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ConfigError(ValueError):
    pass


def _hostname(value: str) -> str | None:
    try:
        parsed = urlparse(value.strip() if "://" in value else "//" + value.strip())
        hostname = parsed.hostname
    except ValueError:
        return None
    return None if hostname is None else hostname.lower()


def is_loopback_host(host: str) -> bool:
    hostname = _hostname(host)
    return hostname is not None and hostname in _LOOPBACK_HOSTS


def is_loopback_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and parsed.username is None
        and parsed.hostname is not None
        and parsed.hostname.lower() in _LOOPBACK_HOSTS
    )


@dataclass(frozen=True)
class Settings:
    api_key: str
    ollama_base_url: str
    embedding_model: str
    context_version: str
    chroma_host: str
    chroma_port: int
    chroma_collection: str
    embedding_batch_size: int
    chunk_chars: int
    chunk_overlap_chars: int
    max_files: int
    max_file_bytes: int
    max_total_bytes: int
    chat_provider: str = "ollama"
    chat_model: str = ""
    gemini_api_key: str = ""

    def validate(self) -> None:
        if not self.api_key or not self.api_key.strip():
            raise ConfigError("AI_SERVICE_API_KEY is required")
        if self.chat_provider not in {"ollama", "gemini"}:
            raise ConfigError("AI_CHAT_PROVIDER must be ollama or gemini")
        if self.chat_provider == "gemini" and not self.gemini_api_key.strip():
            raise ConfigError("GEMINI_API_KEY is required when AI_CHAT_PROVIDER=gemini")
        if not is_loopback_url(self.ollama_base_url):
            raise ConfigError("OLLAMA_BASE_URL must be a loopback address")
        if not is_loopback_host(self.chroma_host):
            raise ConfigError("CHROMA_HOST must be a loopback address")
        if self.embedding_batch_size < 1 or self.embedding_batch_size > MAX_EMBEDDING_BATCH_SIZE:
            raise ConfigError("embedding batch size must be between 1 and 128")
        if self.chunk_chars < 256 or self.chunk_chars > 10_000:
            raise ConfigError("chunk chars must be between 256 and 10000")
        if self.chunk_overlap_chars < 0 or self.chunk_overlap_chars >= self.chunk_chars:
            raise ConfigError("chunk overlap must be >= 0 and less than chunk chars")

    @classmethod
    def from_env(cls) -> "Settings":
        settings = cls(
            api_key=os.getenv("AI_SERVICE_API_KEY", ""),
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
            embedding_model=os.getenv("AI_EMBEDDING_MODEL", "nomic-embed-text"),
            context_version=os.getenv("AI_CONTEXT_VERSION", "path-symbol-v1"),
            chroma_host=os.getenv("CHROMA_HOST", "localhost"),
            chroma_port=int(os.getenv("CHROMA_PORT", "8000")),
            chroma_collection=os.getenv("AI_CHROMA_COLLECTION", "askrepo-code-chunks-ai"),
            embedding_batch_size=int(os.getenv("AI_EMBEDDING_BATCH_SIZE", "32")),
            chunk_chars=int(os.getenv("INDEX_CHUNK_CHARS", "1600")),
            chunk_overlap_chars=int(os.getenv("INDEX_CHUNK_OVERLAP_CHARS", "200")),
            max_files=int(os.getenv("INDEX_MAX_FILES", str(MAX_FILES_PER_REQUEST))),
            max_file_bytes=int(os.getenv("INDEX_MAX_FILE_BYTES", str(MAX_FILE_BYTES))),
            max_total_bytes=int(os.getenv("INDEX_MAX_TOTAL_BYTES", str(MAX_TOTAL_BYTES))),
            chat_provider=os.getenv("AI_CHAT_PROVIDER", "ollama").strip().lower(),
            chat_model=os.getenv("AI_CHAT_MODEL", ""),
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        )
        settings.validate()
        return settings
