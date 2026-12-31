"""Langfuse tracing (D81) - the "AI view" on top of the logs.

Logs say WHERE a request broke and how long each step took. A Langfuse trace shows the same request as a tree
you can click: ask -> check -> retrieve (which pages) -> generate (model, tokens, and - only if allowed - the
prompt and answer). The trace id is the SAME id as in the logs and the API response, so you can jump between them.

OPTIONAL, like the cache: no keys in .env -> tracing is off and the app works exactly the same.
A Langfuse problem (wrong key, site down, slow network) never becomes an error for the user:
every call here is wrapped, and Langfuse sends its data in the background (no extra waiting time).

Settings (.env):
    LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY   from your Langfuse project (Settings -> API keys)
    LANGFUSE_BASE_URL     https://cloud.langfuse.com (EU, default) or https://us.cloud.langfuse.com
    TRACING_ENABLED       false -> off even when keys are set (tests always switch it off)
    TRACE_CONTENT         false (default) -> only facts are sent: lengths, counts, pages, model, tokens, timings.
                          true -> also the question, the prompt with the source text, and the answer.
                          Use true only on your laptop with test questions - never for real customer data.
"""
import os
from contextlib import contextmanager

from policypilot.logging_setup import get_logger, safe

log = get_logger("trace")

_client = None
_checked = False


def enabled() -> bool:
    return (bool(os.getenv("LANGFUSE_PUBLIC_KEY")) and bool(os.getenv("LANGFUSE_SECRET_KEY"))
            and os.getenv("TRACING_ENABLED", "true").lower() == "true")


def capture_text() -> bool:
    return os.getenv("TRACE_CONTENT", "false").lower() == "true"


def start():
    """Called once at API startup: connect and check the keys. Never raises."""
    global _client, _checked
    _checked = True
    _client = None
    if not enabled():
        log.info("tracing=off reason=%s", "disabled" if os.getenv("LANGFUSE_PUBLIC_KEY") else "no_LANGFUSE_keys")
        return None
    try:
        from langfuse import get_client
        client = get_client()
        if client.auth_check() is False:
            raise ValueError("Langfuse rejected the keys")
        _client = client
        log.info("tracing=on host=%s content=%s", os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"),
                 "full" if capture_text() else "facts_only")
    except Exception as error:
        log.warning("tracing=off error=%s detail=%r (app works without it)", type(error).__name__, safe(error))
    return _client


def stop():
    """At API shutdown: send what is still waiting in the background queue."""
    if _client is not None:
        try:
            _client.flush()
        except Exception:
            pass


def is_on() -> bool:
    return _client is not None


@contextmanager
def observe(name: str, as_type: str = "span", **fields):
    """One box in the Langfuse tree. Yields the span (or None when tracing is off). Never raises its own errors;
    an error from the code inside is marked on the span and then continues normally."""
    if _client is None:
        yield None
        return
    try:
        manager = _client.start_as_current_observation(name=name, as_type=as_type, **fields)
        span = manager.__enter__()
    except Exception as error:
        log.warning("trace_span_skipped name=%s error=%s", name, type(error).__name__)
        yield None
        return
    try:
        yield span
    except BaseException as error:
        update(span, level="ERROR", status_message=type(error).__name__)
        _exit(manager, error)
        raise
    _exit(manager, None)


def _exit(manager, error):
    try:
        if error is None:
            manager.__exit__(None, None, None)
        else:
            manager.__exit__(type(error), error, error.__traceback__)
    except Exception:
        pass


def update(span, **fields):
    """Add input/output/metadata to a span. Silently does nothing when tracing is off or the update fails."""
    if span is None:
        return
    try:
        span.update(**{k: v for k, v in fields.items() if v is not None})
    except Exception:
        pass


def record_llm(model: str, usage: dict | None, system: str, prompt: str, answer: str, fallback_reason: str = None):
    """Called after the LLM answered: fill the current 'generate' box with model + tokens (+ text if allowed)."""
    if _client is None:
        return
    fields = {"model": model, "metadata": {"prompt_chars": len(prompt), "answer_chars": len(answer)}}
    if usage:
        fields["usage_details"] = usage
    if fallback_reason:                      # Gemini failed and Groq answered: show it as a warning in the tree
        fields["level"] = "WARNING"
        fields["status_message"] = f"Gemini failed ({fallback_reason}) -> Groq answered"
    if capture_text():
        fields["input"] = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        fields["output"] = answer
    try:
        _client.update_current_generation(**fields)
    except Exception:
        pass


def traced(name: str, as_type: str, details):
    """Wrap a LangGraph node in its own Langfuse box; details(result) -> what to show as the box's output."""
    def decorator(node):
        def wrapper(state):
            with observe(name, as_type=as_type) as span:
                result = node(state)
                update(span, output=details(result))
                return result
        wrapper.__name__ = getattr(node, "__name__", name)
        return wrapper
    return decorator
