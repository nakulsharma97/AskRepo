from __future__ import annotations

from .answers import AnswerSource, GeneratedAnswer
from .config import Settings
from .errors import ApiError
from .schemas import AskRequest, AskResponse, AskSource, SearchRequest
from .search import SearchService

MAX_CONTEXT_CHARS = 12_000
INSUFFICIENT_ANSWER = (
    "The indexed repository does not provide enough evidence to answer this question."
)


class QuestionService:
    """Port of RepositoryQuestionService."""

    def __init__(self, settings: Settings, search_service: SearchService, answer_generator) -> None:
        self.settings = settings
        self.search_service = search_service
        self.answer_generator = answer_generator

    def ask(self, request: AskRequest) -> AskResponse:
        if request.context is not None:
            results = request.context
        else:
            limit = request.limit or 6
            retrieval = self.search_service.search(SearchRequest(
                userId=request.userId,
                repositoryId=request.repositoryId,
                commitSha=request.commitSha,
                question=request.question,
                limit=limit,
            ))
            results = retrieval.results
        context = self._bounded_sources(results)
        branch = results[0].branch if results else None
        if not context:
            return self._response(request, branch, INSUFFICIENT_ANSWER, True, [])

        try:
            generated = self.answer_generator.generate(request.question.strip(), context)
        except ApiError:
            raise
        except Exception as exc:
            raise ApiError(
                503, "LOCAL_CHAT_MODEL_UNAVAILABLE",
                "Chat model is unavailable.", True,
            ) from exc

        if not isinstance(generated, GeneratedAnswer):
            generated = GeneratedAnswer(**generated)

        sources_by_id = {source.source_id: source for source in context}
        cited: list[AnswerSource] = []
        seen: set[str] = set()
        for source_id in generated.sourceIds or []:
            if source_id in sources_by_id and source_id not in seen:
                seen.add(source_id)
                cited.append(sources_by_id[source_id])
        answer = (generated.answer or "").strip()
        if generated.insufficientEvidence or not answer or not cited:
            return self._response(request, branch, INSUFFICIENT_ANSWER, True, [])

        return self._response(
            request,
            branch,
            answer,
            False,
            [
                AskSource(
                    sourceId=source.source_id,
                    filePath=source.file_path,
                    lineStart=source.line_start,
                    lineEnd=source.line_end,
                    branch=source.branch,
                    commitSha=source.commit_sha,
                    snippet=source.snippet,
                    score=source.score,
                )
                for source in cited
            ],
        )

    def _bounded_sources(self, results) -> list[AnswerSource]:
        sources: list[AnswerSource] = []
        remaining = MAX_CONTEXT_CHARS
        for result in results:
            size = len(result.snippet)
            if size > remaining:
                continue
            sources.append(AnswerSource(
                source_id=f"S{len(sources) + 1}",
                file_path=result.filePath,
                line_start=result.lineStart,
                line_end=result.lineEnd,
                branch=result.branch,
                commit_sha=result.commitSha,
                snippet=result.snippet,
                score=result.score,
            ))
            remaining -= size
        return sources

    def _response(self, request: AskRequest, branch: str | None, answer: str,
                  insufficient: bool, sources: list[AskSource]) -> AskResponse:
        return AskResponse(
            repositoryId=request.repositoryId,
            branch=branch,
            commitSha=request.commitSha,
            question=request.question.strip(),
            answer=answer,
            insufficientEvidence=insufficient,
            sources=sources,
        )
