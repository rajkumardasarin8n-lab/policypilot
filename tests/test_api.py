"""The FastAPI contract (D56): statuses, validation, errors. The RAG graph is faked."""
import pytest
from fastapi.testclient import TestClient

import policypilot.api.main as api
from policypilot.graph.answer_graph import NOT_FOUND

SOURCE = {"number": 1, "document": "Doc", "file_name": "a.pdf", "uin": "X1", "page_start": 11, "page_end": 11,
          "section": "Cataract"}


class FakeGraph:
    def invoke(self, state):
        q = state["question"]
        if "boom" in q:
            raise RuntimeError("Both LLMs failed")
        if "which" in q:
            return {"clarify": {"insurers": ["Go Digit", "ICICI Lombard"], "message": "Which insurer?"},
                    "answer": "Which insurer?", "sources": [], "chunks": []}
        if "moon" in q:
            return {"clarify": None, "answer": NOT_FOUND, "sources": [], "chunks": []}
        return {"clarify": None, "answer": "25% [1]", "llm": "gemini:fake", "sources": [SOURCE],
                "chunks": [{"doc_title": "Doc", "file_name": "a.pdf", "uin": "X1", "page_start": 11, "page_end": 11,
                            "section_title": "Cataract"}]}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "build_graph", lambda: FakeGraph())
    monkeypatch.setattr(api, "get_model", lambda: None)          # do not load the embedding model
    with TestClient(api.app) as c:
        yield c


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["cache"] in ("on", "off")


def test_answered(client):
    body = client.post("/ask", json={"question": "cataract limit in ICICI?"}).json()
    assert body["status"] == "answered"
    assert body["sources"][0]["uin"] == "X1"
    assert body["retrieved"][0]["page_start"] == 11


def test_clarify_returns_buttons(client):
    body = client.post("/ask", json={"question": "which insurer cataract?"}).json()
    assert body["status"] == "clarify"
    assert body["clarify_insurers"] == ["Go Digit", "ICICI Lombard"]


def test_not_found(client):
    assert client.post("/ask", json={"question": "space travel to the moon?"}).json()["status"] == "not_found"


def test_too_short_question_rejected(client):
    assert client.post("/ask", json={"question": "hi"}).status_code == 422


def test_both_llms_down_gives_503(client):
    assert client.post("/ask", json={"question": "boom question"}).status_code == 503