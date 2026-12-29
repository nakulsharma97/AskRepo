from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import ApiError
from app.main import create_app


def settings(api_key="secret"):
    return Settings(
        api_key=api_key,
        ollama_base_url="http://localhost:11434",
        embedding_model="nomic-embed-text",
        context_version="path-symbol-v1",
        chroma_host="localhost",
        chroma_port=8000,
        chroma_collection="askrepo-code-chunks-ai",
        embedding_batch_size=2,
        chunk_chars=256,
        chunk_overlap_chars=32,
        max_files=10,
        max_file_bytes=1000,
        max_total_bytes=5000,
    )


class FakeEmbedder:
    def __init__(self):
        self.calls = []

    def embed_batch(self, texts):
        self.calls.append(texts)
        return [[float(index + 1), 0.5] for index, _ in enumerate(texts)]


class FakeStore:
    def __init__(self):
        self.records = {}
        self.upsert_calls = 0
        self.deleted = []

    def upsert(self, ids, embeddings, documents, metadatas):
        self.upsert_calls += 1
        assert len(ids) == len(embeddings) == len(documents) == len(metadatas)
        for item_id, embedding, document, metadata in zip(ids, embeddings, documents, metadatas):
            self.records[item_id] = {"embedding": embedding, "document": document, "metadata": metadata}

    def existing_ids(self, ids):
        return {item_id for item_id in ids if item_id in self.records}

    def get_where(self, where, limit=None, include_embeddings=False):
        records = [
            {"id": item_id, **record}
            for item_id, record in self.records.items()
            if all(
                str(record["metadata"].get(key)) == str(value)
                for clause in where["$and"]
                for key, value in clause.items()
            )
        ]
        return records if limit is None else records[:limit]

    def delete(self, ids):
        for item_id in ids:
            self.deleted.append(item_id)
            self.records.pop(item_id, None)


def payload():
    return {
        "userId": "12345",
        "repositoryId": 42,
        "branch": "main",
        "commitSha": "a" * 40,
        "files": [
            {
                "filePath": "src/Auth.java",
                "blobSha": "b" * 40,
                "content": "class Auth {\n" + "\n".join(
                    "public void authenticate() {}" for _ in range(29)
                ) + "\n}",
            }
        ],
    }


def make_client():
    embedder = FakeEmbedder()
    store = FakeStore()
    app = create_app(settings(), embedder=embedder, vector_store=store)
    return TestClient(app), embedder, store


def test_health_is_public():
    client, _, _ = make_client()
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "askrepo-ai-service"}


def test_index_requires_service_token():
    client, _, store = make_client()
    response = client.post("/index", json=payload())
    assert response.status_code == 401
    assert response.json()["code"] == "SERVICE_AUTH_REQUIRED"
    assert store.records == {}


def test_index_rejects_wrong_token():
    client, _, _ = make_client()
    response = client.post("/index", json=payload(), headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401


def test_index_chunks_with_line_numbers_and_embedding_context():
    client, embedder, store = make_client()
    response = client.post("/index", json=payload(), headers={"Authorization": "Bearer secret"})

    assert response.status_code == 200
    body = response.json()
    assert body["indexedModel"] == "nomic-embed-text+path-symbol-v1"
    assert body["chunkCount"] == len(body["chunks"]) >= 2
    first = body["chunks"][0]
    assert first["filePath"] == "src/Auth.java"
    assert first["lineStart"] == 1
    assert first["lineEnd"] >= 1
    assert first["chunkIndex"] == 0
    assert body["chunks"][-1]["lineEnd"] == 31
    records = list(store.records.values())
    assert len(records) == body["chunkCount"]
    assert any(record["metadata"]["filePath"] == "src/Auth.java" for record in records)
    embedding_inputs = [text for batch in embedder.calls for text in batch]
    assert any("Repository source file: Auth.java" in text for text in embedding_inputs)
    assert all(record["metadata"]["commitSha"] == "a" * 40 for record in records)
    assert all(record["metadata"]["githubUserId"] == "12345" for record in records)
    assert all(record["metadata"]["repositoryId"] == "42" for record in records)


def test_rerun_does_not_create_duplicates():
    client, _, store = make_client()
    headers = {"Authorization": "Bearer secret"}

    first = client.post("/index", json=payload(), headers=headers)
    second = client.post("/index", json=payload(), headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["chunks"] == second.json()["chunks"]
    assert len(store.records) == first.json()["chunkCount"]


def test_reindex_same_commit_removes_obsolete_ranges_and_files():
    client, _, store = make_client()
    headers = {"Authorization": "Bearer secret"}
    first_body = payload()
    first_body["files"].append({
        "filePath": "src/Removed.java",
        "blobSha": "c" * 40,
        "content": "class Removed {}\n",
    })

    first = client.post("/index", json=first_body, headers=headers)
    second_body = payload()
    second_body["files"][0]["content"] = "class Auth {}\n"
    second = client.post("/index", json=second_body, headers=headers)

    assert first.status_code == second.status_code == 200
    expected_ids = {chunk["id"] for chunk in second.json()["chunks"]}
    assert set(store.records) == expected_ids
    assert {record["metadata"]["filePath"] for record in store.records.values()} == {"src/Auth.java"}


class FailingEmbedder(FakeEmbedder):
    def __init__(self, fail_on):
        super().__init__()
        self.fail_on = fail_on

    def embed_batch(self, texts):
        if len(self.calls) + 1 == self.fail_on:
            raise ApiError(503, "EMBEDDING_SERVICE_UNAVAILABLE", "Embedding provider is unavailable.")
        return super().embed_batch(texts)


class FailingUpsertStore(FakeStore):
    def __init__(self, fail_on):
        super().__init__()
        self.fail_on = fail_on

    def upsert(self, ids, embeddings, documents, metadatas):
        if self.upsert_calls + 1 == self.fail_on:
            self.upsert_calls += 1
            raise ApiError(503, "EMBEDDING_SERVICE_UNAVAILABLE", "Vector store is unavailable.")
        super().upsert(ids, embeddings, documents, metadatas)


class PartialFailingUpsertStore(FakeStore):
    def __init__(self, fail_on):
        super().__init__()
        self.fail_on = fail_on

    def upsert(self, ids, embeddings, documents, metadatas):
        self.upsert_calls += 1
        if self.upsert_calls == self.fail_on:
            super().upsert(ids[:1], embeddings[:1], documents[:1], metadatas[:1])
            raise ApiError(503, "EMBEDDING_SERVICE_UNAVAILABLE", "Vector store is unavailable.")
        for item_id, embedding, document, metadata in zip(ids, embeddings, documents, metadatas):
            self.records[item_id] = {"embedding": embedding, "document": document, "metadata": metadata}


class PartialFailingDeleteStore(FakeStore):
    def delete(self, ids):
        if ids:
            super().delete(ids[:1])
            raise ApiError(503, "EMBEDDING_SERVICE_UNAVAILABLE", "Vector store is unavailable.")
        super().delete(ids)


def test_embedding_failure_stores_no_partial_chunks():
    store = FakeStore()
    app = create_app(settings(), embedder=FailingEmbedder(fail_on=2), vector_store=store)
    client = TestClient(app)

    response = client.post("/index", json=payload(), headers={"Authorization": "Bearer secret"})

    assert response.status_code == 503
    assert store.upsert_calls == 0
    assert store.records == {}


def test_upsert_failure_rolls_back_new_chunks():
    store = FailingUpsertStore(fail_on=2)
    app = create_app(settings(), embedder=FakeEmbedder(), vector_store=store)
    client = TestClient(app)

    response = client.post("/index", json=payload(), headers={"Authorization": "Bearer secret"})

    assert response.status_code == 503
    assert store.records == {}
    assert store.deleted


def test_upsert_failure_keeps_previously_stored_chunks():
    store = FailingUpsertStore(fail_on=3)
    app = create_app(settings(), embedder=FakeEmbedder(), vector_store=store)
    client = TestClient(app)
    headers = {"Authorization": "Bearer secret"}

    assert client.post("/index", json=payload(), headers=headers).status_code == 200
    previous = dict(store.records)
    store.upsert_calls = 1  # fail on the second batch of the retry

    response = client.post("/index", json=payload(), headers=headers)

    assert response.status_code == 503
    assert store.records == previous
    assert store.deleted == []


def test_partial_batch_failure_removes_new_vectors_but_preserves_existing_ids():
    seed_store = FakeStore()
    seed_client = TestClient(create_app(settings(), embedder=FakeEmbedder(), vector_store=seed_store))
    headers = {"Authorization": "Bearer secret"}
    first_body = payload()
    first_body["files"].insert(0, {
        "filePath": "src/Keep.java",
        "blobSha": "c" * 40,
        "content": "class Keep {}\n",
    })
    assert seed_client.post("/index", json=first_body, headers=headers).status_code == 200
    previous = dict(seed_store.records)
    keep_id = next(
        item_id for item_id, record in previous.items()
        if record["metadata"]["filePath"] == "src/Keep.java"
    )

    store = PartialFailingUpsertStore(fail_on=2)
    store.records = dict(previous)
    client = TestClient(create_app(settings(), embedder=FakeEmbedder(), vector_store=store))
    changed_body = {
        **first_body,
        "files": [
            first_body["files"][0],
            {
                **first_body["files"][1],
                "content": first_body["files"][1]["content"].replace("authenticate", "authorize"),
            },
        ],
    }

    response = client.post("/index", json=changed_body, headers=headers)

    assert response.status_code == 503
    assert store.records == previous
    assert store.deleted
    assert keep_id not in store.deleted


def test_failed_stale_cleanup_restores_the_previous_snapshot():
    seed_store = FakeStore()
    seed_client = TestClient(create_app(settings(), embedder=FakeEmbedder(), vector_store=seed_store))
    headers = {"Authorization": "Bearer secret"}
    first_body = payload()
    first_body["files"].append({
        "filePath": "src/Removed.java",
        "blobSha": "c" * 40,
        "content": "class Removed {}\n",
    })
    assert seed_client.post("/index", json=first_body, headers=headers).status_code == 200
    previous = dict(seed_store.records)

    store = PartialFailingDeleteStore()
    store.records = dict(previous)
    client = TestClient(create_app(settings(), embedder=FakeEmbedder(), vector_store=store))
    changed_body = payload()
    changed_body["files"][0]["content"] = "class Auth {}\n"

    response = client.post("/index", json=changed_body, headers=headers)

    assert response.status_code == 503
    assert store.records == previous


def test_index_rejects_model_mismatch():
    client, _, _ = make_client()
    body = payload()
    body["embeddingModel"] = "other-model"
    response = client.post("/index", json=body, headers={"Authorization": "Bearer secret"})
    assert response.status_code == 400
    assert response.json()["code"] == "MODEL_MISMATCH"
