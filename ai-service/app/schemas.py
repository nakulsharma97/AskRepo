from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class FileInput(BaseModel):
    filePath: str = Field(min_length=1, max_length=1024)
    blobSha: str = Field(min_length=1, max_length=64)
    content: str

    @field_validator("filePath")
    @classmethod
    def validate_file_path(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class IndexRequest(BaseModel):
    userId: str = Field(min_length=1, max_length=64)
    repositoryId: int = Field(gt=0)
    branch: str = Field(min_length=1, max_length=255)
    commitSha: str = Field(min_length=40, max_length=40)
    embeddingModel: str | None = None
    contextVersion: str | None = None
    files: list[FileInput] = Field(min_length=1)

    @field_validator("commitSha")
    @classmethod
    def validate_commit_sha(cls, value: str) -> str:
        if any(char not in "0123456789abcdefABCDEF" for char in value):
            raise ValueError("commitSha must be a 40-character hex string")
        return value.lower()

    @field_validator("userId", "branch")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class IndexedChunk(BaseModel):
    id: str
    filePath: str
    blobSha: str
    chunkIndex: int
    lineStart: int
    lineEnd: int
    contentSha256: str


class IndexResponse(BaseModel):
    indexedModel: str
    embeddingModel: str
    contextVersion: str
    chunkCount: int
    chunks: list[IndexedChunk]


class SearchRequest(BaseModel):
    userId: str = Field(min_length=1, max_length=64)
    repositoryId: int = Field(gt=0)
    commitSha: str = Field(min_length=40, max_length=40)
    question: str = Field(min_length=1, max_length=1000)
    limit: int | None = Field(default=None, ge=1, le=20)
    embeddingModel: str | None = None

    @field_validator("commitSha")
    @classmethod
    def validate_commit_sha(cls, value: str) -> str:
        if any(char not in "0123456789abcdefABCDEF" for char in value):
            raise ValueError("commitSha must be a 40-character hex string")
        return value.lower()

    @field_validator("userId", "question")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class SearchResult(BaseModel):
    id: str
    filePath: str
    lineStart: int
    lineEnd: int
    branch: str
    commitSha: str
    snippet: str
    score: float


class SearchResponse(BaseModel):
    question: str
    results: list[SearchResult]


class AskContextSource(BaseModel):
    filePath: str
    lineStart: int
    lineEnd: int
    branch: str
    commitSha: str
    snippet: str
    score: float


class AskRequest(BaseModel):
    userId: str = Field(min_length=1, max_length=64)
    repositoryId: int = Field(gt=0)
    commitSha: str = Field(min_length=40, max_length=40)
    question: str = Field(min_length=1, max_length=1000)
    limit: int | None = Field(default=None, ge=1, le=8)
    context: list[AskContextSource] | None = None

    @field_validator("commitSha")
    @classmethod
    def validate_commit_sha(cls, value: str) -> str:
        if any(char not in "0123456789abcdefABCDEF" for char in value):
            raise ValueError("commitSha must be a 40-character hex string")
        return value.lower()

    @field_validator("userId", "question")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class AskSource(BaseModel):
    sourceId: str
    filePath: str
    lineStart: int
    lineEnd: int
    branch: str
    commitSha: str
    snippet: str
    score: float


class AskResponse(BaseModel):
    repositoryId: int
    branch: str | None
    commitSha: str
    question: str
    answer: str
    insufficientEvidence: bool
    sources: list[AskSource]
