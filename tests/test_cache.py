"""Redis answer cache (D70). A tiny in-memory fake replaces Redis, so no server is needed."""
import pytest
from fastapi.testclient import TestClient

import policypilot.api.main as api
from policypilot import cache


class FakeRedis:
    def __init__(self):
        self.store, self.ttl = {}, {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, ex=None):
        self.store[key], self.ttl[key] = value, ex


class BrokenRedis:
    def get(self, key):
        raise ConnectionError("redis down")

    def set(self, key, value, ex=None):
        raise ConnectionError("redis down")


@pytest.fixture
def fake_cache(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(cache, "_client", fake)
    monkeypatch.setattr(cache, "_version", "test")
    return fake


def test_no_redis_url_means_cache_off(monkeypatch):
    monkeypatch.setattr(cache, "_client", None)
    assert cache.connect("") is False and not cache.is_on()


def test_unreachable_redis_means_cache_off_not_an_error():
    assert cache.connect("redis://127.0.0.1:1") is False          # nothing listens on port 1


def test_same_question_different_spelling_same_key(fake_cache):
    assert cache.key_for("What is the cataract limit?") == cache.key_for("  what IS the cataract   limit ")


def test_prompt_or_index_change_gives_new_key(monkeypatch):
    cache.set_version("prompt A", "29|2026-12-17")
    first = cache.key_for("q")
    cache.set_version("prompt B", "29|2026-12-17")
    assert cache.key_for("q") != first
    cache.set_version("prompt B", "29|2026-12-18")                  # a document re-indexed
    assert cache.key_for("q") != first


def test_put_and_get_with_expiry(fake_cache):
    cache.put("q", {"status": "answered", "answer": "25% [1]"})
    assert cache.get("q")["answer"] == "25% [1]"
    assert list(fake_cache.ttl.values()) == [cache.TTL_SECONDS]


def test_clarify_and_errors_are_not_stored(fake_cache):
    cache.put("q1", {"status": "clarify", "answer": "Which insurer?"})
    cache.put("q2", {"status": "error", "answer": "boom"})
    assert fake_cache.store == {}


def test_broken_redis_never_raises(monkeypatch):
    monkeypatch.setattr(cache, "_client", BrokenRedis())
    assert cache.get("q") is None
    cache.put("q", {"status": "answered", "answer": "x"})            # no exception


class CountingGraph:
    calls = 0

    def invoke(self, state):
        CountingGraph.calls += 1
        return {"clarify": None, "answer": "25% [1]", "llm": "gemini:fake", "sources": [], "chunks": []}


@pytest.fixture
def client(monkeypatch, fake_cache):
    CountingGraph.calls = 0
    monkeypatch.setattr(api, "build_graph", lambda: CountingGraph())
    monkeypatch.setattr(api, "get_model", lambda: None)
    monkeypatch.setattr(cache, "connect", lambda url=None: True)     # keep the fake client set above
    monkeypatch.setattr(api, "index_state", lambda: "test")
    with TestClient(api.app) as c:
        yield c


def test_second_ask_is_served_from_cache(client):
    first = client.post("/ask", json={"question": "cataract limit in ICICI?"}).json()
    second = client.post("/ask", json={"question": "Cataract limit in ICICI"}).json()
    assert first["cached"] is False and second["cached"] is True
    assert second["answer"] == first["answer"]
    assert CountingGraph.calls == 1                                   # the RAG pipeline ran only once


def test_use_cache_false_always_runs_the_pipeline(client):
    client.post("/ask", json={"question": "cataract limit in ICICI?"})
    body = client.post("/ask", json={"question": "cataract limit in ICICI?", "use_cache": False}).json()
    assert body["cached"] is False and CountingGraph.calls == 2


def test_health_shows_cache_state(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["cache"] == "on"
