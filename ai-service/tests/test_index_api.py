from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def settings(api_key="secret"):
    return Settings(
        api_key=api_key,
        ollama_base_url="http://localhost:11434",
        embedding_model="nomic-embed-text",
        context_version="path-symbol-v1",
        chroma_host="localhost",
        chroma_port=8000,
        chroma_collection="repomind-code-chunks-ai",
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

    def upsert(self, ids, embeddings, documents, metadatas):
        self.upsert_calls += 1
        assert len(ids) == len(embeddings) == len(documents) == len(metadatas)
        for item_id, embedding, document, metadata in zip(ids, embeddings, documents, metadatas):
            self.records[item_id] = {"embedding": embedding, "document": document, "metadata": metadata}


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
    assert response.json() == {"status": "ok", "service": "repomind-ai-service"}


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


def test_index_rejects_model_mismatch():
    client, _, _ = make_client()
    body = payload()
    body["embeddingModel"] = "other-model"
    response = client.post("/index", json=body, headers={"Authorization": "Bearer secret"})
    assert response.status_code == 400
    assert response.json()["code"] == "MODEL_MISMATCH"
