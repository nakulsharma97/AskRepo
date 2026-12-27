from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError

from .answers import ChatAnswerGenerator
from .auth import require_service_token
from .config import ConfigError, Settings
from .embeddings import OllamaEmbeddings
from .errors import ApiError, api_error_handler, validation_error_handler
from .indexing import IndexingService
from .questions import QuestionService
from .schemas import (
    AskRequest,
    AskResponse,
    IndexRequest,
    IndexResponse,
    SearchRequest,
    SearchResponse,
)
from .search import SearchService
from .vector_store import ChromaVectorStore


def create_app(
    settings: Settings | None = None,
    embedder=None,
    vector_store=None,
    answer_generator=None,
) -> FastAPI:
    if settings is None:
        try:
            settings = Settings.from_env()
        except ConfigError as exc:
            raise RuntimeError(str(exc)) from exc
    else:
        settings.validate()

    app = FastAPI(title="RepoMind AI Service", version="0.1.0")
    app.state.settings = settings
    app.state.embedder = embedder or OllamaEmbeddings(settings.ollama_base_url, settings.embedding_model)
    app.state.vector_store = vector_store or ChromaVectorStore(
        settings.chroma_host, settings.chroma_port, settings.chroma_collection
    )
    app.state.indexing = IndexingService(settings, app.state.embedder, app.state.vector_store)
    app.state.search = SearchService(settings, app.state.embedder, app.state.vector_store)
    app.state.answer_generator = answer_generator or ChatAnswerGenerator(settings)
    app.state.questions = QuestionService(settings, app.state.search, app.state.answer_generator)

    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "repomind-ai-service"}

    @app.post("/index", response_model=IndexResponse, dependencies=[Depends(require_service_token)])
    def index(request: IndexRequest) -> IndexResponse:
        return app.state.indexing.index(request)

    @app.post("/search", response_model=SearchResponse, dependencies=[Depends(require_service_token)])
    def search(request: SearchRequest) -> SearchResponse:
        return app.state.search.search(request)

    @app.post("/ask", response_model=AskResponse, dependencies=[Depends(require_service_token)])
    def ask(request: AskRequest) -> AskResponse:
        return app.state.questions.ask(request)

    return app
