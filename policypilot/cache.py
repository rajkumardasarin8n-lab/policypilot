"""Answer cache (Redis). OPTIONAL: the app works exactly the same without it.

What it does: a question that was already answered is returned from Redis in milliseconds,
with no database search and no Gemini call (saves time and the free Gemini limit).

Safety rules:
  * No REDIS_URL in .env, Redis down, or Redis slow (> 1 s)  ->  cache is skipped, the app answers normally.
    A cache problem never becomes an error for the user.
  * The key contains a VERSION = hash of the system prompt + the document index state. Change the prompt
    or re-index a document and the version changes, so old answers are never served (they simply expire).
  * Answers expire after CACHE_TTL_SECONDS (default 24 hours).
  * Only "answered" and "not_found" results are stored (clarify needs no LLM anyway; errors are never stored).

Works with any Redis-protocol server: Upstash (free, used here), Render Key Value, Amazon ElastiCache (Valkey).
"""
import hashlib
import json
import os
import re

from policypilot.logging_setup import get_logger, safe

log = get_logger("cache")

TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", str(24 * 3600)))
TIMEOUT_SECONDS = 1.0
CACHED_STATUSES = {"answered", "not_found"}

_client = None          # the Redis connection, or None when the cache is off
_version = "v0"         # set at API startup: prompt + index state


def connect(url: str | None = None):
    """Connect once at startup. Returns True if the cache is on. Never raises."""
    global _client
    url = url if url is not None else os.getenv("REDIS_URL", "")
    if not url:
        _client = None
        log.info("cache=off reason=no_REDIS_URL")
        return False
    try:
        import redis
        client = redis.Redis.from_url(url, socket_timeout=TIMEOUT_SECONDS, socket_connect_timeout=TIMEOUT_SECONDS,
                                      decode_responses=True)
        client.ping()
        _client = client
        log.info("cache=on ttl_s=%d", TTL_SECONDS)
        return True
    except Exception as error:                       # missing package, wrong URL, server down -> no cache
        log.warning("cache=off error=%s detail=%r (app works without it)", type(error).__name__, safe(error, 100))
        _client = None
        return False


def set_version(system_prompt: str, index_state: str):
    """Old answers become invisible when the prompt or the indexed documents change."""
    global _version
    _version = hashlib.sha256(f"{system_prompt}|{index_state}".encode()).hexdigest()[:12]


def is_on() -> bool:
    return _client is not None


def key_for(question: str) -> str:
    """Same question with different case/spacing/final '?' -> same key."""
    normalized = re.sub(r"\s+", " ", question.lower()).strip().rstrip("?.! ")
    return f"policypilot:answer:{_version}:{hashlib.sha256(normalized.encode()).hexdigest()}"


def get(question: str) -> dict | None:
    if _client is None:
        return None
    try:
        value = _client.get(key_for(question))
        return json.loads(value) if value else None
    except Exception as error:
        log.warning("cache_read_skipped error=%s", type(error).__name__)
        return None


def put(question: str, response: dict) -> None:
    if _client is None or response.get("status") not in CACHED_STATUSES:
        return
    try:
        _client.set(key_for(question), json.dumps(response), ex=TTL_SECONDS)
    except Exception as error:
        log.warning("cache_write_skipped error=%s", type(error).__name__)


def get_text(kind: str, text: str) -> str | None:
    """Small helper for other cached values (e.g. query rewrites). Not tied to the prompt version."""
    if _client is None:
        return None
    try:
        return _client.get(f"policypilot:{kind}:{hashlib.sha256(text.strip().lower().encode()).hexdigest()}")
    except Exception:
        return None


def put_text(kind: str, text: str, value: str, ttl: int = TTL_SECONDS) -> None:
    if _client is None:
        return
    try:
        _client.set(f"policypilot:{kind}:{hashlib.sha256(text.strip().lower().encode()).hexdigest()}", value, ex=ttl)
    except Exception:
        pass
