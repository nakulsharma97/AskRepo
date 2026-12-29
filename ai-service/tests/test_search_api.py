from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.search import bm25_scores, rank, Candidate


def settings():
    return Settings(
        api_key="secret",
        ollama_base_url="http://localhost:11434",
        embedding_model="nomic-embed-text",
        context_version="path-symbol-v1",
        chroma_host="localhost",
        chroma_port=8000,
        chroma_collection="askrepo-code-chunks-ai",
        embedding_batch_size=32,
        chunk_chars=256,
        chunk_overlap_chars=32,
        max_files=10,
        max_file_bytes=1000,
        max_total_bytes=5000,
    )


class FakeEmbedder:
    def embed_batch(self, texts):
        return [[1.0, 0.0] for _ in texts]


class ScopedStore:
    """In-memory store that applies the same scope filter as Chroma."""

    def __init__(self, records=None, vector_hits=None, leak_on_query=False):
        self.records = records or []
        self.vector_hits = vector_hits
        self.leak_on_query = leak_on_query
        self.last_where = None
        self.last_limit = None

    @staticmethod
    def _matches(record, where):
        for clause in where["$and"]:
            for key, value in clause.items():
                if str(record["metadata"].get(key)) != str(value):
                    return False
        return True

    def upsert(self, ids, embeddings, documents, metadatas):
        raise NotImplementedError

    def query(self, embedding, where, limit):
        self.last_where = where
        if self.vector_hits is not None:
            return self.vector_hits[:limit]
        matched = [record for record in self.records if self._matches(record, where)]
        return [
            {"id": record["id"], "document": record["document"], "metadata": record["metadata"], "distance": 0.1}
            for record in matched[:limit]
        ]

    def get_where(self, where, limit=None):
        self.last_limit = limit
        return [
            {"id": record["id"], "document": record["document"], "metadata": record["metadata"]}
            for record in self.records
            if self._matches(record, where)
        ][:limit]


def record(user_id, repo_id, commit, path, content, distance=0.1, branch="main"):
    return {
        "id": f"{user_id}-{repo_id}-{commit}-{branch}-{path}",
        "document": content,
        "metadata": {
            "githubUserId": user_id,
            "repositoryId": str(repo_id),
            "branch": branch,
            "commitSha": commit,
            "filePath": path,
            "lineStart": 1,
            "lineEnd": 2,
            "blobSha": "b" * 40,
            "contentSha256": "c" * 64,
            "chunkIndex": 0,
        },
    }


def make_client(store):
    app = create_app(settings(), embedder=FakeEmbedder(), vector_store=store)
    return TestClient(app), store


def search_payload(**overrides):
    body = {
        "userId": "user-a",
        "repositoryId": 42,
        "commitSha": "a" * 40,
        "question": "authenticate user",
        "limit": 5,
    }
    body.update(overrides)
    return body


def test_search_uses_scope_filter_and_never_returns_other_users_code():
    a = "a" * 40
    records = [
        record("user-a", 42, a, "src/Auth.java", "public void authenticate() {}"),
        record("user-b", 42, a, "src/SecretB.java", "authenticate secret code for user b"),
        record("user-a", 43, a, "src/OtherRepo.java", "authenticate other repository"),
        record("user-a", 42, "b" * 40, "src/OldCommit.java", "authenticate old commit"),
    ]
    client, store = make_client(ScopedStore(records=records))

    response = client.post("/search", json=search_payload(), headers={"Authorization": "Bearer secret"})

    assert response.status_code == 200
    results = response.json()["results"]
    assert results
    assert all(item["filePath"] == "src/Auth.java" for item in results)
    assert "user-b" not in response.text
    assert "SecretB" not in response.text
    assert "OtherRepo" not in response.text
    assert "OldCommit" not in response.text
    assert store.last_where == {
        "$and": [
            {"githubUserId": "user-a"},
            {"repositoryId": "42"},
            {"commitSha": a},
        ]
    }
    assert store.last_limit == 200


def test_search_deduplicates_chunks_from_two_branches_sharing_commit():
    a = "a" * 40
    records = [
        record("user-a", 42, a, "src/Auth.java", "public void authenticate() {}", branch="main"),
        record("user-a", 42, a, "src/Auth.java", "public void authenticate() {}", branch="release"),
    ]
    client, _ = make_client(ScopedStore(records=records))

    response = client.post("/search", json=search_payload(question="authenticate"),
                           headers={"Authorization": "Bearer secret"})

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 1
    assert results[0]["filePath"] == "src/Auth.java"


def test_search_drops_leaked_vector_hits_with_wrong_scope():
    a = "a" * 40
    owned = record("user-a", 42, a, "src/Auth.java", "authenticate here")
    leaked = record("user-b", 42, a, "src/SecretB.java", "authenticate secret")
    store = ScopedStore(
        records=[owned],
        vector_hits=[
            {"id": leaked["id"], "document": leaked["document"], "metadata": leaked["metadata"], "distance": 0.0},
            {"id": owned["id"], "document": owned["document"], "metadata": owned["metadata"], "distance": 0.2},
        ],
    )
    client, _ = make_client(store)

    response = client.post("/search", json=search_payload(), headers={"Authorization": "Bearer secret"})

    assert response.status_code == 200
    results = response.json()["results"]
    assert results
    assert all(item["filePath"] == "src/Auth.java" for item in results)
    assert "SecretB" not in response.text


def test_search_finds_keyword_only_match_with_bm25():
    a = "a" * 40
    records = [
        record("user-a", 42, a, "src/Auth.java", "public void authenticate() {}"),
        record("user-a", 42, a, "src/Util.java", "completely unrelated helper"),
    ]
    store = ScopedStore(records=records, vector_hits=[])
    client, _ = make_client(store)

    response = client.post(
        "/search",
        json=search_payload(question="authenticate"),
        headers={"Authorization": "Bearer secret"},
    )

    assert response.status_code == 200
    results = response.json()["results"]
    assert any(item["filePath"] == "src/Auth.java" for item in results)
    assert all(item["filePath"] != "src/Util.java" for item in results)


def test_search_requires_service_token():
    client, _ = make_client(ScopedStore(records=[]))
    response = client.post("/search", json=search_payload())
    assert response.status_code == 401
    assert response.json()["code"] == "SERVICE_AUTH_REQUIRED"


def test_bm25_scores_relevant_document_higher():
    scores = bm25_scores(
        "authenticate",
        [["public", "void", "authenticate"], ["unrelated", "helper"]],
    )
    assert scores[0] > scores[1] == 0.0


def test_ranker_prefers_path_and_semantic_matches():
    candidates = [
        Candidate("c1", "src/Auth.java", 1, 2, "main", "a" * 40, "public void authenticate() {}"),
        Candidate("c2", "src/Util.java", 1, 2, "main", "a" * 40, "helper"),
    ]
    ranked = rank("where is auth", candidates, {"c1": 0.9, "c2": 0.1}, 5)
    assert ranked[0][0].id == "c1"
    assert 0.0 <= ranked[0][1] <= 1.0
