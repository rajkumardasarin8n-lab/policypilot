"""D79: one logging setup - trace id on every line, steps timed, errors with traceback, no private text."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

import policypilot.api.main as api
from policypilot.graph import answer_graph
from policypilot.logging_setup import (JsonFormatter, TraceIdFilter, log_step, reset_trace_id, safe,
                                       set_trace_id, setup_logging)


class Collect(logging.Handler):
    """Keeps every log record of the 'pp' loggers so a test can look at them."""
    def __init__(self):
        super().__init__()
        self.records = []
        self.addFilter(TraceIdFilter())

    def emit(self, record):
        self.records.append(record)

    def lines(self):
        return [f"trace={r.trace_id} {r.levelname} {r.getMessage()}" for r in self.records]


@pytest.fixture
def logs():
    setup_logging()
    handler = Collect()
    logger = logging.getLogger("pp")
    logger.addHandler(handler)
    yield handler
    logger.removeHandler(handler)


def test_every_graph_step_is_logged_with_the_trace_id(logs):
    """Off-topic question: check -> out_of_scope, no database and no LLM needed."""
    token = set_trace_id("abc123")
    try:
        answer_graph.build_graph().invoke({"question": "What is the capital of France?"})
    finally:
        reset_trace_id(token)
    lines = logs.lines()
    assert any("step=check" in line and "route=out_of_scope" in line for line in lines)
    assert any("step=out_of_scope" in line and "blocked:off_topic" in line for line in lines)
    assert all(line.startswith("trace=abc123") for line in lines)        # LangGraph keeps the request's id


def test_a_failing_step_logs_the_traceback_and_still_fails(logs):
    @log_step("retrieve", lambda r: "")
    def broken(state):
        raise ValueError("database down")

    with pytest.raises(ValueError):
        broken({})
    record = logs.records[-1]
    assert record.levelname == "ERROR" and "step=retrieve" in record.getMessage() and "status=failed" in record.getMessage()
    assert record.exc_info is not None                                   # the full traceback is in the log


def test_passwords_in_urls_are_hidden():
    assert safe("Error connecting to rediss://default:S3cret@eu1.upstash.io:6379") == \
        "Error connecting to rediss://***@eu1.upstash.io:6379"


def test_json_format_is_one_valid_json_object_per_line():
    record = logging.LogRecord("pp.api", logging.INFO, __file__, 1, "step=request ms=%d", (12,), None)
    record.trace_id = "t1"
    line = json.loads(JsonFormatter().format(record))
    assert line["severity"] == "INFO" and line["trace_id"] == "t1" and line["message"] == "step=request ms=12"


# ---------- API ----------
class FakeGraph:
    def invoke(self, state):
        if "crash" in state["question"]:
            raise KeyError("chunks")                                     # a bug, not an LLM outage
        return {"clarify": None, "answer": "25% [1]", "llm": "gemini:fake", "sources": [], "chunks": []}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "build_graph", lambda: FakeGraph())
    monkeypatch.setattr(api, "get_model", lambda: None)
    with TestClient(api.app) as c:
        yield c


def test_request_line_has_the_same_trace_id_as_the_response_and_no_question_text(client, logs):
    question = "secret personal cataract question for my mother?"
    body = client.post("/ask", json={"question": question, "use_cache": False}).json()
    request_lines = [line for line in logs.lines() if "step=request" in line]
    assert request_lines and request_lines[-1].startswith(f"trace={body['trace_id']}")
    assert all("mother" not in line for line in logs.lines())            # privacy: never the question text


def test_unexpected_error_gives_500_with_trace_id_and_a_logged_traceback(client, logs):
    response = client.post("/ask", json={"question": "crash this please", "use_cache": False})
    assert response.status_code == 500 and "trace" in response.json()["detail"]
    error = [r for r in logs.records if r.levelname == "ERROR"][-1]
    assert error.exc_info is not None and "error=KeyError" in error.getMessage()
