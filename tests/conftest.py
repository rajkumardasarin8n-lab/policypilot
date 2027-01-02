"""Shared setup for all tests.

Run all tests:            .venv\\Scripts\\python.exe -m pytest
Only the fast ones:       .venv\\Scripts\\python.exe -m pytest -m "not db"

Rules:
  * No test ever calls Gemini or Groq: the guard below makes any real LLM call FAIL the test.
    (So running the tests never uses your free Gemini limit.)
  * Tests never use your real Redis cache either (it starts off; cache tests use a fake).
  * Tests never send traces to Langfuse and never open a connection pool (D80, D81).
  * Tests marked "db" read the Supabase database (read-only: they never change anything).
    They are skipped automatically if DATABASE_URL is not set.
"""
import os

import pytest
from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault("GEMINI_API_KEY", "test-key-not-used")
os.environ.setdefault("GROQ_API_KEY", "test-key-not-used")


@pytest.fixture(autouse=True)
def no_real_llm_calls(monkeypatch):
    """Guard: if any code tries to reach Gemini or Groq, the test fails instead of spending quota."""
    from policypilot.graph import llm

    def blocked(*args, **kwargs):
        raise AssertionError("A test tried to call a real LLM - use a fake instead")

    monkeypatch.setattr(llm, "call_gemini", blocked)
    monkeypatch.setattr(llm, "call_groq", blocked)


@pytest.fixture(autouse=True)
def no_real_cache(monkeypatch):
    """Tests never use your real Redis (Upstash): the cache starts OFF; cache tests install a fake."""
    from policypilot import cache
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(cache, "_client", None)


@pytest.fixture(autouse=True)
def no_real_tracing_or_pool(monkeypatch):
    """Tests never send traces to Langfuse and never keep a pool of Supabase connections open (D80, D81)."""
    from policypilot import db, tracing
    monkeypatch.setenv("TRACING_ENABLED", "false")
    monkeypatch.setenv("DB_POOL_ENABLED", "false")
    monkeypatch.setattr(tracing, "_client", None)
    monkeypatch.setattr(db, "_pool", None)


@pytest.fixture(autouse=True)
def no_rate_limits(monkeypatch):
    """Tests ask many questions quickly: limits off and counters empty, except in the rate-limit tests (D89)."""
    from policypilot import ratelimit
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("DAILY_QUESTION_LIMIT", "0")
    ratelimit.reset()


@pytest.fixture
def fake_llm(monkeypatch):
    """Replace the answer model with a fake that returns a fixed text. Usage: fake_llm("The limit is 5% [1].")"""
    import policypilot.graph.answer_graph as answer_graph
    calls = {}

    def set_reply(reply: str, model: str = "gemini:fake"):
        def fake_call(system, prompt):
            calls["system"], calls["prompt"] = system, prompt
            return reply, model
        monkeypatch.setattr(answer_graph, "call_llm", fake_call)
        return calls
    return set_reply


def make_chunk(n: int, **extra) -> dict:
    """A retrieved chunk as the answer step receives it."""
    chunk = {"doc_title": f"Doc {n}", "file_name": f"doc{n}.pdf", "uin": None, "product_code": None,
             "page_start": n, "page_end": n, "section_title": f"Section {n}", "content": f"text {n}", "chunk_index": n}
    chunk.update(extra)
    return chunk


@pytest.fixture
def db():
    """Read-only connection to the real database (skips the test if DATABASE_URL is missing)."""
    url = os.getenv("DATABASE_URL")
    if not url or "test-key" in url:
        pytest.skip("DATABASE_URL not set")
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(url, row_factory=dict_row) as conn:
        yield conn
