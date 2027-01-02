"""Step 4a: PolicyPilot as a web API (FastAPI).

Any app (our Streamlit screen, Postman, another team's system) can now ask a question over HTTP.

Run:   .venv\\Scripts\\python.exe -m uvicorn policypilot.api.main:app --reload
Docs:  http://127.0.0.1:8000/docs   (FastAPI builds this test page automatically)

Endpoints:
  GET  /health -> {"status": "ok"}                     (is the server up?)
  POST /ask    {"question": "..."} -> answer + sources  (the RAG pipeline)
"""
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from policypilot import cache, db, ratelimit, tracing
from policypilot.logging_setup import get_logger, reset_trace_id, set_trace_id, setup_logging
from policypilot.graph.answer_graph import NOT_FOUND, SYSTEM_PROMPT, build_graph
from policypilot.ingest.embedder import get_model


# ---------- 1. Request and response shapes (Pydantic checks them for us) ----------
class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500,
                          examples=["What is the cataract limit in ICICI Lombard Arogya Sanjeevani?"])
    use_cache: bool = True              # evaluation scripts send False so every run tests the live pipeline
    include_context: bool = False       # D82: evaluation only - also return the TEXT of each retrieved chunk


class Source(BaseModel):
    number: int
    document: str
    file_name: str | None
    uin: str | None = None              # product UIN incl. version (D65)
    page_start: int
    page_end: int
    section: str | None
    text: str | None = None             # chunk text, only when the request asked include_context (D82)


setup_logging()                         # D79: one format, trace id on every line, LOG_LEVEL from .env
log = get_logger("api")


class AskResponse(BaseModel):
    status: str                         # "answered" | "clarify" | "not_found" | "out_of_scope" (D76)
    answer: str
    sources: list[Source]
    clarify_insurers: list[str]         # filled only when status = "clarify" (UI shows them as buttons)
    version_options: list[str] = []     # D74: 2+ versions of one product were used -> UI offers "only this version"
    llm: str | None                     # which model answered ("gemini:..." / "groq:..."); None if no LLM was needed
    retrieved: list[Source] = []        # ALL chunks given to the LLM (cited or not) -> shows where a miss happened
    time_ms: int
    cached: bool = False                # True = answered from the Redis cache (no search, no LLM call)
    trace_id: str = ""                  # D76: one id per request, also in the log line (and later Langfuse)
    guardrail_flags: list[str] = []     # D76: what the guardrails blocked or removed


# ---------- 2. Startup: load the heavy things ONCE, not on every question ----------
graph = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global graph
    started = time.perf_counter()
    db.open_pool()              # D80: a few database connections, opened once and reused
    tracing.start()             # D81: Langfuse, optional (off without keys)
    graph = build_graph()       # compile the LangGraph once
    cache.connect()             # optional Redis cache: off if REDIS_URL is missing or Redis is unreachable
    cache.set_version(SYSTEM_PROMPT, index_state())
    get_model()                 # load the embedding model now, so the first question is not slow
    log.info("startup=complete ms=%d cache=%s db_pool=%s tracing=%s", (time.perf_counter() - started) * 1000,
             "on" if cache.is_on() else "off", db.pool_stats()["pool"], "on" if tracing.is_on() else "off")
    yield
    tracing.stop()              # send the last traces before the server stops
    db.close_pool()


app = FastAPI(title="PolicyPilot API", version="0.1", lifespan=lifespan)


# ---------- 3. Endpoints ----------
def index_state() -> str:
    """Changes whenever a document is (re)indexed -> the cache version changes -> no stale answers."""
    try:
        with db.connection() as conn:
            row = conn.execute("select count(*) as n, max(indexed_at) as last from documents "
                               "where status = 'indexed'").fetchone()
        return f"{row['n']}|{row['last']}"
    except Exception:
        return "unknown"


@app.get("/health")
def health(deep: bool = False):
    """deep=true also runs one tiny database query (D89): a weekly ping with it keeps the free Supabase project
    from pausing after a week without activity. The normal check stays instant (Docker/Render call it often)."""
    body = {"status": "ok", "cache": "on" if cache.is_on() else "off", "db": db.pool_stats(),
            "tracing": "on" if tracing.is_on() else "off"}
    if deep:
        try:
            with db.connection() as conn:
                conn.execute("select 1")
            body["database"] = "reachable"
        except Exception as error:
            log.error("step=health_deep status=error error=%s", type(error).__name__)
            raise HTTPException(status_code=503, detail="Database not reachable")
    return body


@app.post("/ask", response_model=AskResponse)
def ask(request: AskRequest, http: Request):
    # "def", not "async def": the pipeline is blocking (DB, model, LLM), so FastAPI runs it in a worker thread
    # and the server can still accept other requests meanwhile.
    wait = ratelimit.check_visitor(ratelimit.visitor_id(http.headers, http.client.host if http.client else None))
    if wait is not None:                # D89: max RATE_LIMIT_PER_MINUTE questions per visitor per minute
        log.warning("step=request status=rate_limited retry_after_s=%d", wait)
        raise HTTPException(status_code=429, headers={"Retry-After": str(wait)},
                            detail=f"Too many questions - please wait {wait} seconds and try again.")
    started = time.perf_counter()
    trace_id = uuid.uuid4().hex         # 32 characters = the format Langfuse uses, so ONE id everywhere (D81)
    token = set_trace_id(trace_id)      # D79: every log line of this request now carries this id
    try:
        with tracing.observe("ask", trace_context={"trace_id": trace_id},
                             input=question_for_trace(request.question)) as root:
            response = answer_request(request, started, trace_id)
            tracing.update(root, output={"status": response.status, "cached": response.cached, "llm": response.llm,
                                         "sources": len(response.sources), "time_ms": response.time_ms,
                                         "flags": response.guardrail_flags,
                                         **({"answer": response.answer} if tracing.capture_text() else {})})
            return response
    finally:
        reset_trace_id(token)


def question_for_trace(question: str):
    """Langfuse gets the question text only when TRACE_CONTENT=true (D81); otherwise just its length."""
    return question if tracing.capture_text() else {"question_chars": len(question.strip())}


def answer_request(request: AskRequest, started: float, trace_id: str) -> AskResponse:
    question = request.question.strip()

    if request.use_cache:
        hit = cache.get(question)
        if hit:                         # answered before: return it without search or LLM
            hit.update(cached=True, trace_id=trace_id, time_ms=int((time.perf_counter() - started) * 1000))
            response = AskResponse(**hit)
            log_request(response, len(question))
            return response

    if ratelimit.daily_cap_reached():   # D89: protects the free AI quota for the whole day
        log.warning("step=request status=daily_cap_reached")
        raise HTTPException(status_code=429, detail="The demo has reached today's question limit - "
                                                    "please try again tomorrow. (Questions asked before still work.)")
    try:
        result = graph.invoke({"question": question})
        if result.get("llm"):           # only questions that really used Gemini/Groq count toward the daily cap
            ratelimit.count_ai_question()
    except RuntimeError as error:       # raised when BOTH Gemini and Groq fail
        log.error("step=request status=error error=%s ms=%d", type(error).__name__, elapsed_ms(started))
        raise HTTPException(status_code=503, detail=f"Answer service unavailable (trace {trace_id})")
    except Exception as error:          # anything else (database down, a bug): full traceback in the log (D79)
        log.exception("step=request status=error error=%s ms=%d", type(error).__name__, elapsed_ms(started))
        raise HTTPException(status_code=500, detail=f"Internal error (trace {trace_id}) - see the API log")

    if result.get("out_of_scope"):
        status = "out_of_scope"
    elif result.get("clarify"):
        status = "clarify"
    elif result["answer"] == NOT_FOUND:
        status = "not_found"
    else:
        status = "answered"

    response = AskResponse(
        status=status,
        answer=result["answer"],
        sources=result.get("sources", []),
        clarify_insurers=(result.get("clarify") or {}).get("insurers", []),
        llm=result.get("llm"),
        version_options=result.get("version_options") or [],
        trace_id=trace_id,
        guardrail_flags=result.get("guardrail_flags") or [],
        retrieved=[{"number": n, "document": c.get("doc_title") or "", "file_name": c.get("file_name"), "uin": c.get("uin"),
                    "page_start": c["page_start"], "page_end": c["page_end"], "section": c.get("section_title")}
                   for n, c in enumerate(result.get("chunks") or [], start=1)],
        time_ms=int((time.perf_counter() - started) * 1000),
    )
    cache.put(question, response.model_dump())     # cached WITHOUT chunk text (D82)
    if request.include_context:                     # evaluation: RAGAS needs the text the LLM actually saw
        for source, chunk in zip(response.retrieved, result.get("chunks") or []):
            source.text = chunk.get("content")
    log_request(response, len(question))
    return response


def elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def log_request(response: AskResponse, question_length: int):
    """One summary line per request. No question text or answer text (privacy) - only facts about it."""
    log.info("step=request ms=%d status=%s cached=%s llm=%s sources=%d question_chars=%d flags=%s",
             response.time_ms, response.status, response.cached, response.llm, len(response.sources),
             question_length, ",".join(response.guardrail_flags) or "-")
