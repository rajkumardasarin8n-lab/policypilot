"""One logging setup for the whole app (D79) - the Python version of one log4j.xml.

Every log line carries the request's trace id (like MDC in Java), so one search shows a request's whole journey:
    2026-12-19 10:42:01 INFO  graph    trace=a1b2c3 step=retrieve ms=640 docs=1 chunks=5

Settings (.env):
    LOG_LEVEL   INFO (default) | DEBUG (more detail) | WARNING (only problems)
    LOG_FORMAT  text (default, easy to read) | json (one JSON object per line - for Cloud Run / log search tools)

Privacy rule: never log question text, answer text, chunk text or secrets - only facts about them
(lengths, counts, ids, timings, model names, error types).
"""
import contextvars
import functools
import json
import logging
import os
import re
import sys
import time
import traceback

# The trace id of the request being handled. A ContextVar is per request (per thread / task), so two requests
# running at the same time never mix their ids.
_trace_id = contextvars.ContextVar("trace_id", default="-")

# Libraries that are chatty at INFO level ("Could not reach the Hub ... offline mode", "No device provided").
NOISY_LIBRARIES = ("huggingface_hub", "sentence_transformers", "transformers", "httpx", "httpcore", "urllib3",
                   "google_genai", "groq")

_configured = False


def set_trace_id(trace_id: str):
    """Call once at the start of a request. Returns a token so the old value can be restored."""
    return _trace_id.set(trace_id)


def reset_trace_id(token):
    _trace_id.reset(token)


def get_trace_id() -> str:
    return _trace_id.get()


class TraceIdFilter(logging.Filter):
    """Adds record.trace_id to every log line."""
    def filter(self, record):
        record.trace_id = _trace_id.get()
        return True


class HideHealthChecks(logging.Filter):
    """Uvicorn writes one access line per call. /health is called every few seconds by Docker and the UI,
    so those lines are dropped (a failing health check still shows: the container turns 'unhealthy')."""
    def filter(self, record):
        return "/health" not in record.getMessage()


class JsonFormatter(logging.Formatter):
    def format(self, record):
        line = {"time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname,
                "severity": record.levelname,          # Google Cloud Logging reads "severity"
                "logger": record.name, "trace_id": getattr(record, "trace_id", "-"), "message": record.getMessage()}
        if record.exc_info:
            line["traceback"] = "".join(traceback.format_exception(*record.exc_info))
        return json.dumps(line)


def setup_logging():
    """Configure logging once. Safe to call many times."""
    global _configured
    if _configured:
        return
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    handler = logging.StreamHandler(sys.stdout)         # stdout: terminal, `docker compose logs`, Cloud Run all read it
    handler.addFilter(TraceIdFilter())
    if os.getenv("LOG_FORMAT", "text").lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)-9s trace=%(trace_id)s %(message)s",
                                               "%Y-%m-%d %H:%M:%S"))
    app_logger = logging.getLogger("pp")
    app_logger.setLevel(level)
    app_logger.handlers = [handler]
    app_logger.propagate = False                        # do not print every line twice via the root logger
    for name in NOISY_LIBRARIES:
        logging.getLogger(name).setLevel(logging.ERROR)
    logging.getLogger("uvicorn.access").addFilter(HideHealthChecks())   # D80: /health every 10 s drowned the log
    _configured = True


def get_logger(name: str) -> logging.Logger:
    """get_logger("graph") -> logger "pp.graph". All app loggers live under "pp", configured once above."""
    return logging.getLogger(f"pp.{name}")


SECRET_IN_URL = re.compile(r"(\w+://)[^/\s@]*@")     # rediss://default:PASSWORD@host -> rediss://***@host


def safe(text, limit: int = 120) -> str:
    """Shorten an error message and hide any password inside a URL before it goes into a log line."""
    return SECRET_IN_URL.sub(r"\1***@", str(text))[:limit]


def facts(value) -> str:
    """Turn a dict of facts into 'key=value key=value' (lists become counts, None is skipped)."""
    parts = []
    for key, item in value.items():
        if item is None:
            continue
        if isinstance(item, (list, tuple, set)):
            item = ",".join(str(i) for i in item) if key.endswith("_list") else len(item)
            key = key.removesuffix("_list")
        parts.append(f"{key}={item}")
    return " ".join(parts)


def log_step(name: str, summarize):
    """Wrap a LangGraph node: time it, write one INFO line with facts about its result, and on a crash write
    the full traceback (ERROR) before letting the error continue to the API."""
    logger = get_logger("graph")

    def decorator(node):
        @functools.wraps(node)
        def wrapper(state):
            started = time.perf_counter()
            try:
                result = node(state)
            except Exception:
                logger.exception("step=%s ms=%d status=failed", name, (time.perf_counter() - started) * 1000)
                raise
            logger.info("step=%s ms=%d %s", name, (time.perf_counter() - started) * 1000, summarize(result))
            return result
        return wrapper
    return decorator
