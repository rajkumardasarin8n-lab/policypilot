"""D89: rate limits, the deep health check and the Render blueprint."""
from datetime import date

import pytest
import yaml
from fastapi.testclient import TestClient

import policypilot.api.main as api
from policypilot import ratelimit


# ---------- rate limits (pure functions) ----------
def test_visitor_is_the_first_forwarded_address():
    assert ratelimit.visitor_id({"x-forwarded-for": "49.36.1.2, 10.0.0.1"}, "10.0.0.1") == "49.36.1.2"
    assert ratelimit.visitor_id({}, "127.0.0.1") == "127.0.0.1"


def test_per_minute_limit_then_window_moves(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    assert [ratelimit.check_visitor("a", now=t) for t in (0, 1, 2)] == [None, None, None]
    wait = ratelimit.check_visitor("a", now=3)
    assert wait is not None and 1 <= wait <= 60
    assert ratelimit.check_visitor("b", now=3) is None              # other visitors are not affected
    assert ratelimit.check_visitor("a", now=61) is None             # a minute later: allowed again


def test_daily_cap_counts_only_ai_questions_and_resets_next_day(monkeypatch):
    monkeypatch.setenv("DAILY_QUESTION_LIMIT", "2")
    today, tomorrow = date(2027, 1, 3), date(2027, 1, 4)
    assert not ratelimit.daily_cap_reached(today)
    ratelimit.count_ai_question(today)
    ratelimit.count_ai_question(today)
    assert ratelimit.daily_cap_reached(today)
    assert not ratelimit.daily_cap_reached(tomorrow)


def test_zero_means_no_limit(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "0")
    assert all(ratelimit.check_visitor("x", now=0) is None for _ in range(50))


# ---------- through the API ----------
class Graph:
    def __init__(self):
        self.calls = 0

    def invoke(self, state):
        self.calls += 1
        return {"clarify": None, "answer": "36 months [1]", "llm": "gemini:fake", "sources": [], "chunks": []}


@pytest.fixture
def client(monkeypatch):
    graph = Graph()
    monkeypatch.setattr(api, "build_graph", lambda: graph)
    monkeypatch.setattr(api, "get_model", lambda: None)
    with TestClient(api.app) as c:
        c.graph = graph
        yield c


def test_eleventh_question_in_a_minute_gets_429(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "10")
    codes = [client.post("/ask", json={"question": f"waiting period {i}?", "use_cache": False}).status_code
             for i in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_rate_limited_response_says_when_to_retry(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1")
    client.post("/ask", json={"question": "first question?", "use_cache": False})
    response = client.post("/ask", json={"question": "second question?", "use_cache": False})
    assert response.status_code == 429 and "Retry-After" in response.headers and "wait" in response.json()["detail"]


def test_daily_cap_blocks_new_ai_questions(client, monkeypatch):
    monkeypatch.setenv("DAILY_QUESTION_LIMIT", "2")
    codes = [client.post("/ask", json={"question": f"question number {i}?", "use_cache": False}).status_code
             for i in range(3)]
    assert codes == [200, 200, 429] and client.graph.calls == 2     # the 3rd never reached the AI


def test_deep_health_touches_the_database(client, monkeypatch):
    touched = []

    class Conn:
        def execute(self, sql):
            touched.append(sql)

    from contextlib import contextmanager

    @contextmanager
    def fake_connection():
        yield Conn()

    monkeypatch.setattr(api.db, "connection", fake_connection)
    assert "database" not in client.get("/health").json()           # normal check: no database query
    body = client.get("/health", params={"deep": "true"}).json()
    assert body["database"] == "reachable" and touched == ["select 1"]


def test_deep_health_reports_a_database_outage(client, monkeypatch):
    def broken():
        raise ConnectionError("paused")

    monkeypatch.setattr(api.db, "connection", broken)
    assert client.get("/health", params={"deep": "true"}).status_code == 503


# ---------- Render blueprint ----------
def test_render_blueprint_is_safe():
    blueprint = yaml.safe_load(open("render.yaml", encoding="utf-8"))
    services = {s["name"]: s for s in blueprint["services"]}
    api_svc, ui_svc = services["policypilot-api"], services["policypilot-ui"]
    for svc in (api_svc, ui_svc):
        assert svc["plan"] == "free" and svc["branch"] == "main" and svc["autoDeployTrigger"] == "checksPass"
    secrets = {"DATABASE_URL", "GEMINI_API_KEY", "GROQ_API_KEY", "REDIS_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"}
    api_env = {e["key"]: e for e in api_svc["envVars"]}
    for key in secrets:                                              # secrets are typed in Render, never in Git
        assert api_env[key] == {"key": key, "sync": False}
    assert not {e["key"] for e in ui_svc["envVars"]} & secrets       # the UI gets no secrets at all
    assert api_svc["healthCheckPath"] == "/health"
