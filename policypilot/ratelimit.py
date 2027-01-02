"""Rate limits for /ask (D89) - protect the free Gemini/Groq quota once the link is public.

Two limits, both in memory (fine for ONE server instance, which is what the free hosting runs):
  RATE_LIMIT_PER_MINUTE   questions per visitor per minute (default 10). A visitor = their IP address.
  DAILY_QUESTION_LIMIT    questions per day for the WHOLE app that reach the AI (default 300; 0 = no daily cap).
                          Cached answers, refusals and ask-backs do not count: they cost no AI call.

Over a limit -> HTTP 429 with a friendly message and Retry-After. The numbers reset when the server restarts,
which is acceptable for a demo; with several instances this would move to Redis.
"""
import os
import threading
import time
from collections import defaultdict, deque
from datetime import date

_lock = threading.Lock()
_per_visitor: dict[str, deque] = defaultdict(deque)
_day = {"date": None, "count": 0}


def per_minute() -> int:
    return int(os.getenv("RATE_LIMIT_PER_MINUTE", "10"))


def per_day() -> int:
    return int(os.getenv("DAILY_QUESTION_LIMIT", "300"))


def visitor_id(headers, client_host: str | None) -> str:
    """Behind Render / Cloud Run the real visitor is the FIRST address in X-Forwarded-For."""
    forwarded = headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or client_host or "unknown"


def check_visitor(visitor: str, now: float | None = None) -> int | None:
    """Record one question. Returns None if allowed, or the seconds to wait if over the per-minute limit."""
    limit = per_minute()
    if limit <= 0:
        return None
    now = time.monotonic() if now is None else now
    with _lock:
        recent = _per_visitor[visitor]
        while recent and now - recent[0] >= 60:
            recent.popleft()
        if len(recent) >= limit:
            return max(1, int(60 - (now - recent[0])) + 1)
        recent.append(now)
        if len(_per_visitor) > 10_000:                 # forget idle visitors so memory cannot grow forever
            for key in [k for k, v in _per_visitor.items() if not v]:
                del _per_visitor[key]
    return None


def daily_cap_reached(today: date | None = None) -> bool:
    limit = per_day()
    if limit <= 0:
        return False
    today = today or date.today()
    with _lock:
        if _day["date"] != today:
            _day.update(date=today, count=0)
        return _day["count"] >= limit


def count_ai_question(today: date | None = None):
    """Called only when a question really went to the AI (not cached, not refused)."""
    today = today or date.today()
    with _lock:
        if _day["date"] != today:
            _day.update(date=today, count=0)
        _day["count"] += 1


def reset():
    """For tests."""
    with _lock:
        _per_visitor.clear()
        _day.update(date=None, count=0)
