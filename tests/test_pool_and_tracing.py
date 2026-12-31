"""D80 connection pool + quiet health logs, D81 Langfuse tracing (with a FAKE Langfuse - nothing is sent)."""
import logging
import os
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

import policypilot.api.main as api
from policypilot import db as pool, tracing      # 'pool': the name 'db' is the database test fixture
from policypilot.graph import answer_graph, llm
from policypilot.logging_setup import HideHealthChecks


# ---------- D80: connection pool ----------
@pytest.mark.db
def test_pool_reuses_the_same_connection(db, monkeypatch):            # `db` fixture: skips without DATABASE_URL
    monkeypatch.setenv("DB_POOL_ENABLED", "true")
    monkeypatch.setattr(pool, "POOL_MAX", 1)
    try:
        assert pool.open_pool(wait_seconds=10) is not None
        pids = []
        for _ in range(3):                                             # also proves Supabase's pooler is happy:
            with pool.connection() as conn:                            # no prepared-statement errors
                pids.append(conn.execute("select pg_backend_pid() as pid").fetchone()["pid"])
        assert len(set(pids)) == 1                                     # borrowed and returned, not reopened
        assert pool.pool_stats()["pool"] == "on"
    finally:
        pool.close_pool()


def test_pool_that_cannot_start_never_breaks_the_app(monkeypatch):
    monkeypatch.setenv("DB_POOL_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")   # nothing listens on port 1
    assert pool.open_pool(wait_seconds=1) is None
    assert pool.pool_stats() == {"pool": "off"}                   # falls back to one connection per use


def test_pool_switch_off_keeps_the_old_behaviour(monkeypatch):
    monkeypatch.setenv("DB_POOL_ENABLED", "false")
    assert pool.open_pool() is None


def test_health_check_lines_are_hidden_but_questions_are_not():
    hide = HideHealthChecks()
    make = lambda msg: logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, msg, (), None)
    assert not hide.filter(make('127.0.0.1:1 - "GET /health HTTP/1.1" 200'))
    assert hide.filter(make('172.18.0.3:2 - "POST /ask HTTP/1.1" 200'))


# ---------- D81: tracing ----------
class FakeSpan:
    def __init__(self, client, name):
        self.client, self.name = client, name

    def update(self, **fields):
        self.client.updates.append((self.name, fields))


class FakeLangfuse:
    """Records what would be sent to Langfuse."""
    def __init__(self, broken=False):
        self.broken, self.spans, self.updates, self.generations = broken, [], [], []

    @contextmanager
    def start_as_current_observation(self, name, as_type="span", **fields):
        if self.broken:
            raise ConnectionError("Langfuse is down")
        self.spans.append((name, as_type, fields))
        yield FakeSpan(self, name)

    def update_current_generation(self, **fields):
        self.generations.append(fields)

    def flush(self):
        pass

    def everything_sent(self) -> str:
        return repr((self.spans, self.updates, self.generations))


def test_tracing_is_off_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.setenv("TRACING_ENABLED", "true")
    assert tracing.start() is None and not tracing.is_on()
    with tracing.observe("x") as span:
        assert span is None                                            # nothing happens, nothing breaks


class Graph:
    def invoke(self, state):
        return {"clarify": None, "answer": "36 months [1]", "llm": "gemini:fake", "sources": [], "chunks": []}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "build_graph", lambda: Graph())
    monkeypatch.setattr(api, "get_model", lambda: None)
    with TestClient(api.app) as c:
        yield c


def test_request_becomes_one_trace_with_the_same_id_and_no_text(client, monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "_client", fake)
    monkeypatch.setenv("TRACE_CONTENT", "false")
    body = client.post("/ask", json={"question": "my private waiting period question?", "use_cache": False}).json()
    name, as_type, fields = fake.spans[0]
    assert name == "ask" and fields["trace_context"]["trace_id"] == body["trace_id"]   # ONE id: logs, API, Langfuse
    assert fields["input"] == {"question_chars": 35}
    assert "private" not in fake.everything_sent() and "36 months" not in fake.everything_sent()


def test_full_text_only_when_trace_content_is_true(client, monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "_client", fake)
    monkeypatch.setenv("TRACE_CONTENT", "true")
    client.post("/ask", json={"question": "waiting period question?", "use_cache": False})
    assert "waiting period question?" in fake.everything_sent() and "36 months" in fake.everything_sent()


def test_broken_langfuse_never_breaks_an_answer(client, monkeypatch):
    monkeypatch.setattr(tracing, "_client", FakeLangfuse(broken=True))
    response = client.post("/ask", json={"question": "waiting period question?", "use_cache": False})
    assert response.status_code == 200 and response.json()["status"] == "answered"


def test_graph_steps_are_boxes_in_the_tree(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "_client", fake)
    answer_graph.build_graph().invoke({"question": "What is the capital of France?"})
    assert [(n, t) for n, t, _ in fake.spans] == [("check", "guardrail"), ("out_of_scope", "guardrail")]


def test_llm_model_and_tokens_are_recorded(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "_client", fake)
    monkeypatch.setenv("TRACE_CONTENT", "false")

    def fake_gemini(system, prompt, model=llm.GEMINI_MODEL):
        llm._last_usage.set({"input": 1200, "output": 80})
        return "36 months [1]"

    monkeypatch.setattr(llm, "call_gemini", fake_gemini)
    assert llm.call_llm("rules", "SOURCES ... QUESTION: x")[0] == "36 months [1]"
    recorded = fake.generations[-1]
    assert recorded["model"].startswith("gemini:") and recorded["usage_details"] == {"input": 1200, "output": 80}
    assert "input" not in recorded and "output" not in recorded       # no prompt/answer text by default


def test_groq_fallback_is_marked_as_a_warning(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "_client", fake)

    def gemini_down(*args, **kwargs):
        raise TimeoutError("429")

    monkeypatch.setattr(llm, "call_gemini", gemini_down)
    monkeypatch.setattr(llm, "call_groq", lambda system, prompt: "36 months [1]")
    llm.call_llm("rules", "prompt")
    assert fake.generations[-1]["level"] == "WARNING" and "TimeoutError" in fake.generations[-1]["status_message"]
