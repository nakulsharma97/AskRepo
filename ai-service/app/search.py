from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .config import Settings
from .errors import ApiError
from .schemas import SearchRequest, SearchResponse, SearchResult

_TOKEN = re.compile(r"[\w$]+")
_CAMEL_LOWER_UPPER = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_ACRONYM = re.compile(r"([A-Z])([A-Z][a-z])")
_SOURCE_FILE = re.compile(
    r".*\.(java|kt|kts|js|jsx|mjs|cjs|ts|tsx|py|go|rs|cs|cpp|c|h|hpp|rb|php|swift|scala|sql)$"
)
_STOP_WORDS = frozenset({
    "which", "what", "where", "when", "who", "how", "does", "do", "is", "are",
    "the", "a", "an", "and", "or", "to", "for", "of", "in", "on", "with", "that",
    "this", "it", "be", "by", "from", "show", "find", "tell", "me", "code", "file",
    "files", "class",
})
_MAX_TERMS = 12
_MAX_SEARCH_CANDIDATES = 100
_MAX_LEXICAL_CHUNKS = 200
_MAX_LEXICAL_CHARS = 500_000


def normalize(value: str) -> str:
    value = _CAMEL_LOWER_UPPER.sub(r"\1 \2", value)
    value = _CAMEL_ACRONYM.sub(r"\1 \2", value)
    return value.lower()


def token_list(value: str) -> list[str]:
    return _TOKEN.findall(normalize(value))


def tokens(value: str) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for token in token_list(value):
        if token not in seen:
            seen.add(token)
            ordered.append(token)
    return ordered


def terms(value: str) -> list[str]:
    selected: list[str] = []
    seen: set[str] = set()
    for term in token_list(value):
        if len(term) >= 3 and term not in _STOP_WORDS and term not in seen:
            seen.add(term)
            selected.append(term)
        if len(selected) == _MAX_TERMS:
            break
    return selected


def _matches(token_set: set[str], term: str) -> bool:
    return any(token == term or token.startswith(term) for token in token_set)


def _coverage(matches: int, size: int) -> float:
    return 0.0 if size == 0 else matches / size


def clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


@dataclass(frozen=True)
class Candidate:
    id: str
    file_path: str
    line_start: int
    line_end: int
    branch: str
    commit_sha: str
    content: str


def _location_key(candidate: Candidate) -> tuple[str, int, int, str]:
    return (candidate.file_path, candidate.line_start, candidate.line_end, candidate.commit_sha)


def unique_candidates(candidates: list[Candidate]) -> list[Candidate]:
    seen: set[tuple[str, int, int, str]] = set()
    unique: list[Candidate] = []
    for candidate in candidates:
        key = _location_key(candidate)
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique


def rank(
    question: str,
    candidates: list[Candidate],
    vector_scores: dict[str, float],
    limit: int,
) -> list[tuple[Candidate, float]]:
    """Port of CodeChunkSearchRanker.rank."""
    query_terms = terms(question)
    ranked: list[tuple[Candidate, float]] = []
    for candidate in candidates:
        semantic = clamp(vector_scores.get(candidate.id, 0.0))
        path_tokens = set(tokens(candidate.file_path))
        content_tokens = set(tokens(candidate.content))
        path_matches = sum(1 for term in query_terms if _matches(path_tokens, term))
        source_matches = sum(1 for term in query_terms if _matches(content_tokens, term))
        path_coverage = _coverage(path_matches, len(query_terms))
        source_coverage = _coverage(source_matches, len(query_terms))
        source_file = bool(_SOURCE_FILE.fullmatch(candidate.file_path.lower()))
        score = (
            0.45 * semantic
            + 0.20 * source_coverage
            + 0.35 * path_coverage
            + (0.12 if source_file else 0.0)
        )
        ranked.append((candidate, clamp(score)))
    ranked.sort(key=lambda item: (-item[1], item[0].file_path, item[0].line_start, item[0].id))
    deduped: list[tuple[Candidate, float]] = []
    seen: set[tuple[str, int, int, str]] = set()
    for candidate, score in ranked:
        key = _location_key(candidate)
        if key in seen:
            continue
        seen.add(key)
        deduped.append((candidate, score))
        if len(deduped) >= limit:
            break
    return deduped


def bm25_scores(question: str, documents: list[list[str]], k1: float = 1.5, b: float = 0.75) -> list[float]:
    query_terms = terms(question)
    if not query_terms or not documents:
        return [0.0] * len(documents)
    total_docs = len(documents)
    avg_len = sum(len(doc) for doc in documents) / total_docs
    if avg_len == 0:
        return [0.0] * total_docs
    document_frequency: dict[str, int] = {term: 0 for term in query_terms}
    for doc in documents:
        doc_set = set(doc)
        for term in query_terms:
            if term in doc_set:
                document_frequency[term] += 1
    scores: list[float] = []
    for doc in documents:
        length = len(doc)
        score = 0.0
        for term in query_terms:
            tf = doc.count(term)
            if tf == 0:
                continue
            df = document_frequency[term]
            idf = math.log((total_docs - df + 0.5) / (df + 0.5) + 1.0)
            denominator = tf + k1 * (1.0 - b + b * length / avg_len)
            score += idf * (tf * (k1 + 1.0) / denominator)
        scores.append(score)
    return scores


def scope_filter(user_id: str, repository_id: int, commit_sha: str) -> dict:
    return {
        "$and": [
            {"githubUserId": user_id},
            {"repositoryId": str(repository_id)},
            {"commitSha": commit_sha},
        ]
    }


def _in_scope(metadata: dict, user_id: str, repository_id: int, commit_sha: str) -> bool:
    return (
        metadata.get("githubUserId") == user_id
        and str(metadata.get("repositoryId")) == str(repository_id)
        and metadata.get("commitSha") == commit_sha
    )


class SearchService:
    def __init__(self, settings: Settings, embedder, vector_store) -> None:
        self.settings = settings
        self.embedder = embedder
        self.vector_store = vector_store

    def search(self, request: SearchRequest) -> SearchResponse:
        if request.embeddingModel is not None and request.embeddingModel != self.settings.embedding_model:
            raise ApiError(400, "MODEL_MISMATCH", "Requested embedding model is not configured.")

        question = request.question.strip()
        limit = request.limit or 8
        candidate_limit = min(_MAX_SEARCH_CANDIDATES, max(40, limit * 5))
        where = scope_filter(request.userId, request.repositoryId, request.commitSha)

        embedding = self.embedder.embed_batch([question])[0]
        vector_hits = self.vector_store.query(embedding, where, candidate_limit)
        scoped_chunks = self.vector_store.get_where(where, limit=_MAX_LEXICAL_CHUNKS)

        candidates: dict[str, Candidate] = {}
        vector_scores: dict[str, float] = {}

        for hit in vector_hits:
            candidate = self._candidate(hit, request)
            if candidate is None:
                continue
            candidates[candidate.id] = candidate
            try:
                distance = float(hit.get("distance", 1.0))
            except (TypeError, ValueError):
                distance = 1.0
            vector_scores[candidate.id] = max(
                vector_scores.get(candidate.id, 0.0),
                clamp(1.0 - distance),
            )

        scoped_candidates: list[Candidate] = []
        for item in scoped_chunks:
            candidate = self._candidate(item, request)
            if candidate is None:
                continue
            scoped_candidates.append(candidate)
        scoped_candidates = unique_candidates(scoped_candidates)

        budgeted: list[Candidate] = []
        remaining_chars = _MAX_LEXICAL_CHARS
        for candidate in scoped_candidates:
            size = len(candidate.content)
            if size > remaining_chars:
                continue
            budgeted.append(candidate)
            remaining_chars -= size

        corpus = [token_list(candidate.content) for candidate in budgeted]
        scores = bm25_scores(question, corpus)
        keyword_hits = sorted(
            (
                (score, candidate)
                for score, candidate in zip(scores, budgeted)
                if score > 0
            ),
            key=lambda item: (-item[0], item[1].file_path, item[1].line_start),
        )[:candidate_limit]
        for _, candidate in keyword_hits:
            candidates.setdefault(candidate.id, candidate)

        ranked = rank(question, list(candidates.values()), vector_scores, limit)
        results = [
            SearchResult(
                id=candidate.id,
                filePath=candidate.file_path,
                lineStart=candidate.line_start,
                lineEnd=candidate.line_end,
                branch=candidate.branch,
                commitSha=candidate.commit_sha,
                snippet=candidate.content,
                score=score,
            )
            for candidate, score in ranked
        ]
        return SearchResponse(question=question, results=results)

    def _candidate(self, item: dict, request: SearchRequest) -> Candidate | None:
        metadata = item.get("metadata") or {}
        if not _in_scope(metadata, request.userId, request.repositoryId, request.commitSha):
            return None
        try:
            line_start = int(metadata.get("lineStart"))
            line_end = int(metadata.get("lineEnd"))
        except (TypeError, ValueError):
            return None
        if line_start < 1 or line_end < line_start:
            return None
        file_path = metadata.get("filePath")
        branch = metadata.get("branch")
        commit_sha = metadata.get("commitSha")
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            return None
        if not isinstance(file_path, str) or not file_path:
            return None
        if not isinstance(branch, str) or not branch:
            return None
        if not isinstance(commit_sha, str) or not commit_sha:
            return None
        content = item.get("document")
        if not isinstance(content, str):
            content = ""
        return Candidate(
            id=item_id,
            file_path=file_path,
            line_start=line_start,
            line_end=line_end,
            branch=branch,
            commit_sha=commit_sha,
            content=content,
        )
