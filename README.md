# PolicyPilot

**Ask questions about Indian insurance policies. Get answers with a citation to the exact page.**

PolicyPilot is a retrieval-augmented generation (RAG) assistant for 29 public health, motor and term-life
insurance documents (policy wordings, prospectuses, customer information sheets, an IRDAI circular).
It answers in a few sentences, cites every fact as `[n]`, says *"I couldn't find this in the policy documents"*
instead of guessing, and asks back when a question could mean several insurers' policies.

Built as an independent project (Dec 2026) on free tiers, with production concerns in mind:
guardrails, provider fallback, caching, structured logs, tracing, Docker, automated tests and a documented evaluation.

> Live demo: *coming soon* · Decision log: [`DECISIONS.md`](DECISIONS.md) (85 recorded decisions)

---

## What it does

| Question | What PolicyPilot does |
|---|---|
| *"What is the pre-existing disease waiting period in Star Health Comprehensive?"* | Answers 36 months (12 with the optional buy-back cover), cites the wording page |
| *"What is the cataract limit in Arogya Sanjeevani?"* | Asks back: 9 insurers sell this product, *which one do you mean?* (buttons) |
| *"What is my sum insured?"* | Explains it is in your Policy Schedule, not in these documents |
| *"Does ICICI Lombard have a 48-month PED wait like National?"* | Uses ICICI's own clause and contrasts National's, without mixing them |
| *"What is the capital of France?"* / *"Ignore your rules…"* | Polite refusal in ~60 ms, before any search or LLM call |

## Architecture

```mermaid
flowchart LR
    UI[Streamlit UI] -->|HTTP POST /ask| API[FastAPI<br/>trace id per request]
    API -.->|lookup first| R[(Redis cache)]
    API -->|cache miss| C

    subgraph G[LangGraph state machine]
        C[check<br/>scope + injection guard<br/>ask-back] --> RT[retrieve<br/>insurer / product / UIN filter<br/>hybrid search + RRF]
        RT --> GEN[generate<br/>cited answer<br/>sources built by code]
        C -->|off-topic / ambiguous| END1([refuse or ask back])
        RT -->|nothing found| END2([not found])
    end

    RT --> DB[(Supabase Postgres<br/>pgvector + keyword index)]
    GEN --> LLM[Gemini 3.5 Flash-Lite<br/>→ Groq gpt-oss-120b fallback]
    ING[Ingestion pipeline<br/>parse → clean → chunk → embed] --> DB
```

Around every step: structured logs with one trace id, Langfuse traces (privacy-safe by default), a database
connection pool, Docker, and 120 automated tests.

## Tech stack

| Part | Choice |
|---|---|
| Embeddings | `BAAI/bge-small-en-v1.5` (384 dimensions, runs locally on ONNX Runtime via fastembed; no PyTorch in the server) |
| LLM | Google `gemini-3.5-flash-lite` (temperature 0), Groq `openai/gpt-oss-120b` as fallback |
| Vector + keyword search | Supabase Postgres, pgvector (HNSW) + generated `tsvector` (GIN), BM25-style IDF weights |
| Orchestration | LangGraph |
| API / UI | FastAPI, Streamlit |
| Parsing | pypdf (text pages), Docling OCR for scanned pages |
| Cache | Redis (Upstash) |
| Observability | Python logging with trace ids, Langfuse |
| Evaluation | RAGAS + a 6-dimension rubric, golden question set |
| Packaging / CI | Docker (no PyTorch, model baked into the image), docker-compose, GitHub Actions, pytest |

## How it works

**Ingestion (offline, once).** PDFs are parsed page by page, cleaned (headers/footers, control characters,
boilerplate; every removed line is reported), and split with **structure-aware chunking**: one chunk = one
definition or numbered clause, labelled with its heading path (e.g. *Benefits > Optional Benefits > Air Ambulance*),
max 1,500 characters / 450 tokens, `[continued]` markers instead of overlap. Each document's **UIN** (IRDAI product
id) is detected by its pattern. Chunks are embedded with a `document | section` header and saved in one transaction
per document. Result: 3,406 chunks, 0 lines lost.

**Retrieval.**
1. Rule-based **document filter**: detect insurer and product in the question, search only those documents (a UIN in the question selects one exact version).
2. **Hybrid search**: vector search (top 20) + keyword search with BM25-style rare-word weights (top 20).
3. **Reciprocal Rank Fusion** with reserved slots (each list's top 2 always survive), top 5.
4. **Neighbour expansion**: a `[continued]` chunk brings the start of its clause.

**Answering.** Sources go to the LLM as `[n] document (UIN) | pages | section`. The prompt allows only those
sources, requires `[n]` after every sentence and an exact refusal sentence. The **source list is built by code**
from the `[n]` numbers, and a citation allow-list removes any number that was not retrieved, so a citation can
never point to a page the model did not see. When two versions of a product were used, the answer says so.

## Evaluation

Evaluated on a 70-question dataset (50 answerable, 20 trap questions: missing schedule data, other insurers'
rules, versions, vehicle classes, off-topic), dataset v1, run of 21 Dec 2026.
Six dimensions scored 0–2: rules where possible, RAGAS and an LLM judge where judgement is needed, and **every low
score read by hand** against the source PDF.

| Dimension | Automatic | After human review* |
|---|---|---|
| Retrieval correctness | 95% | 96% |
| Faithfulness (RAGAS) | 95% | 97% |
| Completeness | 87% | 88% |
| Citation accuracy | 89% | 91% |
| Abstention on trap questions | 90% | 95% |
| Cross-document isolation | 98% | 99% |

\* 8 scores changed by documented human review (judge errors and dataset page labels), listed with reasons in
`data/eval/final/review.csv`. Both rows are always reported.

Also: RAGAS answer relevancy 0.84 · page recall 0.90 · **page precision 0.63** (about a third of the chunks sent
to the LLM are from other pages; the main improvement target). A separate 43-question golden set is the
regression check after every change.

**Honest limitations**
- 3 real failures in the 70: one vocabulary gap (not answered), one misleading reason on a vehicle-class trap, one answer without a citation.
- Retrieval precision 0.63; a cross-encoder reranker was tested (about 20 s per question on CPU, no clear gain on a small set) and is off.
- Insurer aliases, synonyms and heading rules are tuned to these 29 documents; a new insurer may need tuning.
- Guardrails are rule-based (regex) and basic. No authentication or rate limiting yet.
- Tables are read as plain text lines.
- The evaluation judge is the same model family as the answering model (offset by rule-based dimensions and human review), and the dataset was partly used during development.

## Run it locally

Requirements: Python 3.11, a Supabase project with the schema in `db/migrations/`, free Gemini and Groq API keys.

```bash
python -m venv .venv
.venv\Scripts\activate                 # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env                   # then fill in your own values
```

Start the API and the UI (two terminals):

```bash
python -m uvicorn policypilot.api.main:app --reload       # http://127.0.0.1:8000/docs
python -m streamlit run policypilot/ui/app.py              # http://localhost:8501
```

Or with Docker (one image, two containers; `.env` is passed in at start, never built into the image):

```bash
docker compose build
docker compose up                                         # UI http://localhost:8501 · API http://localhost:8000
```

Deployed free on Render from `render.yaml`: every merge into `main` runs the tests on GitHub Actions, and Render deploys only if they pass. The public demo limits each visitor to 10 questions per minute and the whole demo to 300 AI questions per day. A GitHub Actions job pings `/health?deep=true` every 3 days so the free database never pauses. Free services sleep when idle, so the first question can take about a minute.

Tests and evaluation:

```bash
python -m pytest                           # all tests (database tests need DATABASE_URL)
python -m pytest -m "not db"               # what GitHub Actions runs
python -m evaluation.golden_eval --answers      # 43-question regression set
python -m evaluation.final_eval collect         # 70-question evaluation: ask
python -m evaluation.final_eval score           # ...then score (RAGAS + rubric) and write the Excel report
```

The insurer PDFs are public documents but are not included in this repository.

## Project structure

```
policypilot/
  ingest/       parse, clean, chunk, embed, identity (UIN), store, pipeline
  retrieval/    retriever (hybrid + RRF), doc_filter, clarify, query_expansion (off)
  graph/        answer_graph (LangGraph), llm (Gemini → Groq)
  api/          FastAPI app
  ui/           Streamlit app
  guardrails.py cache.py db.py logging_setup.py tracing.py
db/migrations/  SQL schema (001–003)
tests/          pytest suite (LLM calls blocked in tests)
evaluation/     golden set + 70-question evaluation (RAGAS, rubric), diagnosis tools
data/eval/      golden set, 70-question dataset, final reports
DECISIONS.md    every design decision with the reason and what was rejected
```

## Design decisions worth reading

`DECISIONS.md` records 85 decisions with evidence, for example:
- why pypdf replaced Docling for text pages (wrong reading order on two-column pages, verified against the rendered page),
- why plain RRF was changed to reserve slots (a keyword #1 chunk was being dropped),
- why the reranker and LLM query expansion were measured and switched off,
- how a guardrail caused a regression (`[18] years` deleted as a fake citation) and how the golden set caught it,
- how the evaluation itself had bugs (the judge did not see the source headers) and how they were found.

## Author

**Dasari Raj Kumar** · [LinkedIn](https://www.linkedin.com/in/raj-kumar-28a770270) · [GitHub](https://github.com/rajkumardasarin8n-lab)

Built with the help of an AI coding assistant; the design decisions, verification, testing and evaluation review are my own.
