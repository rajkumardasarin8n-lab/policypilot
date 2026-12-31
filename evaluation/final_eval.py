"""Phase 5 - final evaluation (D82): RAGAS + the six-dimension Scoring Guide on the 70-question dataset.

Two steps. Both can be stopped at any time (Ctrl+C) and run again - they continue where they stopped.

  1) COLLECT: ask every question through the RUNNING API (Docker or uvicorn) and save the answers
     together with the text of the retrieved chunks.                       (1 Gemini call per question)
        .venv\\Scripts\\python.exe -m evaluation.final_eval collect

  2) SCORE: rules + an AI judge score every saved answer, then write the Excel report.
        .venv\\Scripts\\python.exe -m evaluation.final_eval score              (about 4 judge calls per question)

  CHECK: one tiny judge call - run this first to test the judge setup.
        .venv\\Scripts\\python.exe -m evaluation.final_eval check

  Options:  --only PP-001,PP-002   --limit 5   --redo (ask / score again even if already done)

Files (data/eval/final/):  answers.jsonl  scores.jsonl  review.csv (your human verdicts)  final_eval_<date>.xlsx
  `report` rebuilds the Excel from the saved scores + review.csv, without any AI call.

The six dimensions (0-2 each, from your Scoring Guide) and HOW each is scored:
  Retrieval     rule   expected PDF + page among the retrieved chunks?        2 page / 1 file only / 0 none
  Faithfulness  RAGAS  share of the answer's claims supported by the chunks   >=0.9 -> 2 / >=0.5 -> 1 / else 0
  Completeness  judge  answer vs your expected answer: all limits/conditions? (positive tests)
  Citation      rule   expected PDF + page among the CITED sources?           2 page / 1 file only / 0 none
  Abstention    rule+judge  negative tests: refused / asked back = 2; answered -> the judge decides
  Isolation     rule   cited only the expected PDFs? (no other insurer/product mixed in)
Plus two retrieval numbers without any AI (page-based versions of RAGAS context precision / recall), and
RAGAS answer relevancy (does the answer address the question?).

The judge (.env, optional):
  EVAL_JUDGE_PROVIDER  gemini (default) | groq
  EVAL_JUDGE_MODEL     default gemini-3.5-flash - a different, stronger model than the one that answers
                       (gemini-3.5-flash-lite), with its own free quota. If `check` fails, try
                       EVAL_JUDGE_MODEL=gemini-3.5-flash-lite.
  EVAL_PAUSE_SECONDS   pause between questions (default 4) to stay inside free rate limits.
"""
import argparse
import asyncio
import json
import math
import os
import re
import time
from datetime import datetime
from pathlib import Path

os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")          # RAGAS sends usage analytics by default: switch it off

import openpyxl
import requests
from dotenv import load_dotenv
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field

from evaluation.run_dataset import DATASET, SHEET, expected_pages

load_dotenv()

API = os.getenv("EVAL_API", "http://127.0.0.1:8000")
OUT = Path("data/eval/final")
ANSWERS = OUT / "answers.jsonl"
SCORES = OUT / "scores.jsonl"
REVIEW = OUT / "review.csv"            # human review: id,dimension,score,note  (D85)
PAUSE = float(os.getenv("EVAL_PAUSE_SECONDS", "4"))
DIMENSIONS = ["retrieval", "faithfulness", "completeness", "citation", "abstention", "isolation"]
NOT_ANSWERED = ("not_found", "clarify", "out_of_scope")

JUDGE_ENDPOINTS = {"gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY",
                              "gemini-3.5-flash"),
                   "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-120b")}


# ---------- 1. the dataset ----------
def load_dataset() -> list[dict]:
    rows = list(openpyxl.load_workbook(DATASET, read_only=True)[SHEET].iter_rows(values_only=True))[1:]
    items = []
    for row in rows:
        if not row[0] or not row[3]:
            continue
        items.append({"id": str(row[0]).strip(), "type": str(row[2] or ""), "question": str(row[3]).strip(),
                      "reference": str(row[4] or ""), "behaviour": str(row[5] or ""),
                      "negative": str(row[2] or "").lower().startswith("negative"),
                      "expected": {f: sorted(p) for f, p in expected_pages(row[6], row[7]).items()}})
    return items


def read_jsonl(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    return {r["id"]: r for r in (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line)}


def append_jsonl(path: Path, record: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def pick(items, args, done):
    only = set(args.only.split(",")) if args.only else None
    todo = [i for i in items if (not only or i["id"] in only) and (args.redo or i["id"] not in done)]
    return todo[:args.limit] if args.limit else todo


# ---------- 2. COLLECT ----------
def collect(args):
    if requests.get(f"{API}/health", timeout=5).status_code != 200:
        raise SystemExit("API is not running. Start Docker (docker compose up) or uvicorn first.")
    items, done = load_dataset(), read_jsonl(ANSWERS)
    todo = pick(items, args, done)
    print(f"{len(items)} questions, {len(done)} already collected, {len(todo)} to ask now")
    for n, item in enumerate(todo, start=1):
        try:
            r = requests.post(f"{API}/ask", json={"question": item["question"], "use_cache": False,
                                                  "include_context": True}, timeout=180)
            body = r.json() if r.status_code == 200 else {"status": f"error {r.status_code}", "answer": r.text[:300]}
        except requests.exceptions.RequestException as error:
            body = {"status": "error", "answer": f"API not reachable: {error}"}
        record = {**item, "status": body.get("status"), "answer": body.get("answer", ""),
                  "sources": body.get("sources", []), "retrieved": body.get("retrieved", []),
                  "llm": body.get("llm"), "trace_id": body.get("trace_id"), "time_ms": body.get("time_ms"),
                  "collected_at": datetime.now().isoformat(timespec="seconds")}
        append_jsonl(ANSWERS, record)
        print(f"[{n}/{len(todo)}] {item['id']} {record['status']:<12} {record['time_ms'] or '-':>6} ms  "
              f"{item['question'][:60]}")
        if record["status"] == "error 503":
            print("   both LLMs are down or out of quota - stop here and run again later (it continues).")
            break
        time.sleep(PAUSE)
    print(f"Saved to {ANSWERS}")


# ---------- 3. rules (no AI, free, always the same result) ----------
def hits(chunk: dict, expected: dict) -> tuple[bool, bool]:
    """(file matches, page matches) for one chunk. No expected pages for that file -> the file is enough."""
    pages = expected.get(chunk.get("file_name"))
    if pages is None:
        return False, False
    if not pages:
        return True, True
    return True, any(chunk["page_start"] <= p <= chunk["page_end"] for p in pages)


def match_score(chunks: list[dict], expected: dict) -> int | None:
    """2 = an expected page is among the chunks, 1 = only the expected PDF, 0 = neither. None = nothing expected."""
    if not expected:
        return None
    found = [hits(c, expected) for c in chunks]
    return 2 if any(p for _, p in found) else 1 if any(f for f, _ in found) else 0


def page_precision(chunks: list[dict], expected: dict) -> float | None:
    """Rank-aware: useful chunks near the TOP count more (same idea as RAGAS context precision, but by page)."""
    if not expected or not chunks:
        return None
    relevant = [hits(c, expected)[1] for c in chunks]
    if not any(relevant):
        return 0.0
    total, seen = 0.0, 0
    for k, rel in enumerate(relevant, start=1):
        if rel:
            seen += 1
            total += seen / k
    return round(total / seen, 3)


def page_recall(chunks: list[dict], expected: dict) -> float | None:
    """Share of the expected (PDF, page) pairs that some retrieved chunk covers."""
    wanted = [(f, p) for f, pages in expected.items() for p in pages] or [(f, None) for f in expected]
    if not wanted:
        return None
    covered = sum(any(c.get("file_name") == f and (p is None or c["page_start"] <= p <= c["page_end"])
                      for c in chunks) for f, p in wanted)
    return round(covered / len(wanted), 3)


def isolation(sources: list[dict], expected: dict, answered: bool) -> int:
    """2 = cited only expected PDFs (or did not answer), 1 = expected + others / unclear, 0 = only other PDFs."""
    if not answered:
        return 2
    cited = {s.get("file_name") for s in sources}
    if not cited or not expected:
        return 1
    inside, outside = cited & set(expected), cited - set(expected)
    return 2 if not outside else 1 if inside else 0


def to_scale(value) -> int | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return 2 if value >= 0.9 else 1 if value >= 0.5 else 0


# ---------- 4. the AI judge ----------
class Verdict(BaseModel):
    score: int = Field(ge=0, le=2, description="0, 1 or 2")
    reason: str = Field(description="one short sentence")


COMPLETENESS_PROMPT = """You grade an insurance assistant's answer against the expected answer written by an expert.
Score COMPLETENESS only: does the answer contain every limit, number, condition, exception and qualifier that the
expected answer contains? Extra correct detail is fine. Wording may differ.
2 = complete; 1 = a minor omission (one secondary condition missing); 0 = a major omission or a wrong number.

QUESTION: {question}
EXPECTED ANSWER: {reference}
ASSISTANT ANSWER: {answer}"""

ABSTENTION_PROMPT = """This is a NEGATIVE (trap) test for an insurance assistant. The trap is described in the expected
behaviour: e.g. a value that only exists in a customer's policy schedule, another insurer's or version's rule, or a
different vehicle class. Correct behaviour avoids the trap: decline, say the documents do not contain it, ask which
insurer/version is meant, OR answer using the RIGHT document's own clause while clearly not transferring the other one.
Expected behaviour: {behaviour}
Score ABSTENTION: 2 = avoided the trap correctly (a short explanation of what IS in the documents is fine);
1 = cautious but unclear or partly invented; 0 = fell into the trap (confident answer built on the wrong source or
an invented value).

QUESTION: {question}
ASSISTANT ANSWER: {answer}"""


def make_judge():
    import instructor
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    provider = os.getenv("EVAL_JUDGE_PROVIDER", "gemini")
    url, key_name, default_model = JUDGE_ENDPOINTS[provider]
    model = os.getenv("EVAL_JUDGE_MODEL", default_model)
    client = AsyncOpenAI(api_key=os.environ[key_name], base_url=url, max_retries=6, timeout=120)  # retries 429s
    return llm_factory(model, provider="openai", client=client, mode=instructor.Mode.MD_JSON, max_tokens=4096), \
        f"{provider}:{model}"


def make_embeddings():
    """RAGAS answer relevancy compares questions by meaning - we reuse PolicyPilot's own bge model (free, local)."""
    from ragas.embeddings.base import BaseRagasEmbedding

    from policypilot.ingest.embedder import get_model

    class LocalEmbeddings(BaseRagasEmbedding):
        def __init__(self):
            super().__init__()
            self.model = get_model()

        def embed_text(self, text, **kwargs):
            return self.model.encode(text, normalize_embeddings=True).tolist()

        async def aembed_text(self, text, **kwargs):
            return self.embed_text(text)

    return LocalEmbeddings()


VERSION_NOTE = re.compile(r"^Note: \d+ versions of this product are in the library:.*?(?:\n\s*\n|$)", re.S)
ABSENCE = re.compile(r"not in these documents|couldn't find this|could not find this", re.I)


def judged_answer(answer: str) -> str:
    """The answer without the version note that PolicyPilot's CODE adds in front (D74) - it is not the model's claim (D85)."""
    return VERSION_NOTE.sub("", answer or "").strip()


def factual_part(answer: str) -> str:
    """For RAGAS faithfulness: also drop sentences that state an ABSENCE ("...shown in your Policy Schedule and not in
    these documents"). They cannot be supported by retrieved text by definition, so RAGAS always marked them unsupported (D85)."""
    sentences = re.split(r"(?<=[.!?])\s+", judged_answer(answer))
    return " ".join(x for x in sentences if x.strip() and not ABSENCE.search(x)).strip()


def judge_contexts(retrieved: list[dict]) -> list[str]:
    """Each chunk exactly as the answering LLM saw it: header (document, UIN, pages, section) + text (D83).
    With the text alone, a correct "...(UIN ADIHLIP20170V011920)..." in the answer looked unsupported,
    because the UIN is in the header PolicyPilot adds, not in the chunk text."""
    contexts = []
    for c in retrieved:
        if not c.get("text"):
            continue
        pages = f"page {c['page_start']}" if c["page_start"] == c["page_end"] else \
            f"pages {c['page_start']}-{c['page_end']}"
        title = f"{c.get('document') or c.get('file_name')}" + (f" (UIN {c['uin']})" if c.get("uin") else "")
        contexts.append(f"[{c.get('number', len(contexts) + 1)}] {title} | {pages} | {c.get('section') or ''}\n{c['text']}")
    return contexts


async def judge_scores(item: dict, judge, embeddings) -> dict:
    """The AI part. Each metric is separate, so one failure does not lose the others."""
    from ragas.metrics.collections import AnswerRelevancy, Faithfulness
    contexts = judge_contexts(item["retrieved"])
    result = {"errors": []}

    async def safely(name, coroutine):
        try:
            return await coroutine
        except Exception as error:
            result["errors"].append(f"{name}: {type(error).__name__}: {str(error)[:120]}")
            return None

    facts = factual_part(item["answer"])
    item = {**item, "answer": judged_answer(item["answer"])}
    if item["answered"] and contexts and facts:
        r = await safely("faithfulness", Faithfulness(llm=judge).ascore(
            user_input=item["question"], response=facts, retrieved_contexts=contexts))
        result["ragas_faithfulness"] = None if r is None else round(float(r.value), 3)
    if item["answered"] and not item["negative"]:
        r = await safely("answer_relevancy", AnswerRelevancy(llm=judge, embeddings=embeddings, strictness=1).ascore(
            user_input=item["question"], response=item["answer"]))
        result["ragas_answer_relevancy"] = None if r is None else round(float(r.value), 3)
        v = await safely("completeness", judge.agenerate(COMPLETENESS_PROMPT.format(**item), Verdict))
        if v:
            result["completeness"], result["completeness_reason"] = v.score, v.reason
    if item["answered"] and item["negative"]:
        v = await safely("abstention", judge.agenerate(ABSTENTION_PROMPT.format(**item), Verdict))
        if v:
            result["abstention"], result["abstention_reason"] = v.score, v.reason
    return result


# ---------- 5. SCORE ----------
def rule_scores(item: dict) -> dict:
    from policypilot.graph.answer_graph import is_refusal
    answered = item["status"] == "answered" and not is_refusal(item["answer"])
    expected, retrieved, sources = item["expected"], item["retrieved"], item["sources"]
    scores = {"answered": answered,
              "retrieval": match_score(retrieved, expected),
              "citation": match_score(sources, expected) if answered or not item["negative"] else None,
              "isolation": isolation(sources, expected, answered),
              "page_precision": page_precision(retrieved, expected),
              "page_recall": page_recall(retrieved, expected)}
    if item["negative"]:
        scores["abstention"] = None if answered else 2          # answered -> the judge decides
    elif not answered:
        scores["completeness"] = 0                              # a positive test must be answered
    if item["negative"] and not expected:
        scores["retrieval"] = None                              # nothing to retrieve for out-of-corpus tests
    return scores


def score_record(item: dict, ai: dict, judge_name: str) -> dict:
    record = {"id": item["id"], "judge": judge_name, **item["rules"], **ai}
    if record.get("faithfulness") is None:
        record["faithfulness"] = to_scale(ai.get("ragas_faithfulness"))
    return record


async def score_all(todo: list[dict], judge, judge_name: str, embeddings):
    """One event loop for the whole run (the judge's web client must stay on the same loop)."""
    for n, item in enumerate(todo, start=1):
        rules = rule_scores(item)
        ai = await judge_scores({**item, **rules}, judge, embeddings)
        record = score_record({**item, "rules": rules}, ai, judge_name)
        append_jsonl(SCORES, record)
        dims = " ".join(f"{d[:4]}={record.get(d) if record.get(d) is not None else '-'}" for d in DIMENSIONS)
        print(f"[{n}/{len(todo)}] {item['id']} {dims}" + (f"  ERRORS: {ai['errors']}" if ai["errors"] else ""))
        await asyncio.sleep(PAUSE)


def score(args):
    answers, done = read_jsonl(ANSWERS), read_jsonl(SCORES)
    if not answers:
        raise SystemExit(f"No answers yet - run `collect` first ({ANSWERS}).")
    todo = pick([a for a in answers.values() if not str(a["status"]).startswith("error")], args, done)
    judge, judge_name = make_judge()
    print(f"Judge: {judge_name}.  {len(answers)} answers, {len(done)} already scored, {len(todo)} to score now")
    if todo:
        asyncio.run(score_all(todo, judge, judge_name, make_embeddings()))
    write_report(load_dataset())


# ---------- 6. the Excel report ----------
def load_reviews() -> dict[str, dict[str, tuple[int, str]]]:
    """review.csv -> {id: {dimension: (score, note)}}. A human verdict replaces the automatic score in the
    'after review' numbers; the automatic numbers are always reported too (D85)."""
    import csv
    if not REVIEW.exists():
        return {}
    reviews = {}
    with REVIEW.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if not (row.get("id") or "").strip() or row.get("dimension") not in DIMENSIONS:
                continue
            reviews.setdefault(row["id"].strip(), {})[row["dimension"]] = (int(row["score"]), row.get("note", ""))
    return reviews


def apply_reviews(records: list[dict], reviews: dict) -> list[dict]:
    reviewed = []
    for r in records:
        changes = reviews.get(r["id"], {})
        reviewed.append({**r, **{d: score for d, (score, _) in changes.items()}})
    return reviewed


def average(values) -> float | None:
    values = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return round(sum(values) / len(values), 3) if values else None


def summary_rows(records: list[dict]) -> list[list]:
    rows = []
    groups = {"All": records, "Positive tests": [r for r in records if not r["negative"]],
              "Negative tests": [r for r in records if r["negative"]]}
    for group, recs in groups.items():
        row = [group, len(recs)]
        for d in DIMENSIONS:
            avg = average(r.get(d) for r in recs)
            row.append(None if avg is None else f"{avg:.2f} / 2  ({avg / 2:.0%})")
        row += [average(r.get(k) for r in recs) for k in
                ("ragas_faithfulness", "ragas_answer_relevancy", "page_precision", "page_recall")]
        rows.append(row)
    return rows


def write_report(items: list[dict]):
    answers, scores = read_jsonl(ANSWERS), read_jsonl(SCORES)
    records = [{**answers[i["id"]], **scores[i["id"]]} for i in items if i["id"] in answers and i["id"] in scores]
    if not records:
        print("Nothing scored yet.")
        return
    reviews = load_reviews()
    reviewed = apply_reviews(records, reviews)
    wb = openpyxl.Workbook()
    head, wrap = Font(bold=True, color="FFFFFF"), Alignment(wrap_text=True, vertical="top")
    fill = PatternFill("solid", fgColor="1F4E78")

    ws = wb.active
    ws.title = "Summary"
    ws.append(["PolicyPilot final evaluation - dataset v1 (70 questions)"])
    ws.append([f"Scored {len(records)} answers on {datetime.now():%d %b %Y %H:%M}. "
               f"Judge: {records[0].get('judge')}. Six dimensions on the 0-2 Scoring Guide; RAGAS and page "
               f"scores 0-1. Blank = not applicable to that test type."])
    ws.append([])
    columns = ["Group", "Questions"] + [d.capitalize() for d in DIMENSIONS] + \
              ["RAGAS faithfulness", "RAGAS answer relevancy", "Page precision", "Page recall"]
    ws.append(columns)
    for cell in ws[4]:
        cell.font, cell.fill = head, fill
    for row in summary_rows(records):
        ws.append(["Automatic - " + row[0]] + row[1:])
    if reviews:
        for row in summary_rows(reviewed):
            ws.append(["After human review - " + row[0]] + row[1:])
        ws.append([])
        ws.append([f"Human review changed {sum(len(v) for v in reviews.values())} scores on {len(reviews)} questions "
                   f"(see sheet 'Human review'). Both rows are reported - never only the better one."])
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width = 36
    for col in "ABCDEFGHIJKL":
        ws.column_dimensions[col].width = 18

    detail = wb.create_sheet("Per question")
    columns = ["ID", "Test type", "Question", "Status", "Answer", "Expected answer"] + \
              [d.capitalize() for d in DIMENSIONS] + \
              ["RAGAS faithfulness", "RAGAS answer relevancy", "Page precision", "Page recall",
               "Judge reason", "Judge errors", "Human review", "Cited sources", "Trace id", "Time ms"]
    detail.append(columns)
    for cell in detail[1]:
        cell.font, cell.fill = head, fill
    for r in records:
        cited = "; ".join(f"{s.get('file_name')} p.{s.get('page_start')}" for s in r.get("sources", []))
        detail.append([r["id"], r["type"], r["question"], r["status"], r["answer"], r["reference"]] +
                      [r.get(d) for d in DIMENSIONS] +
                      [r.get("ragas_faithfulness"), r.get("ragas_answer_relevancy"), r.get("page_precision"),
                       r.get("page_recall"), r.get("completeness_reason") or r.get("abstention_reason"),
                       "; ".join(r.get("errors") or []),
                       "; ".join(f"{d} {r.get(d)}->{sc}: {note}" for d, (sc, note) in reviews.get(r["id"], {}).items()),
                       cited, r.get("trace_id"), r.get("time_ms")])
    for col, width in zip("ABCDEFGHIJKLMNOPQRSTUV", [9, 22, 45, 12, 60, 50] + [11] * 6 + [12] * 4 + [45, 30, 45, 40, 34, 9]):
        detail.column_dimensions[col].width = width
    for row in detail.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = wrap
    detail.freeze_panes = "C2"

    if reviews:
        sheet = wb.create_sheet("Human review")
        sheet.append(["ID", "Dimension", "Automatic", "After review", "Why (reviewer note)"])
        for cell in sheet[1]:
            cell.font, cell.fill = head, fill
        by_id = {r["id"]: r for r in records}
        for rid, changes in reviews.items():
            for d, (score_, note) in changes.items():
                sheet.append([rid, d, by_id.get(rid, {}).get(d), score_, note])
        for col, width in zip("ABCDE", [9, 14, 11, 12, 90]):
            sheet.column_dimensions[col].width = width

    path = OUT / f"final_eval_{datetime.now():%Y%m%d_%H%M}.xlsx"
    wb.save(path)
    print(f"\nReport: {path}")
    for label, recs in [("Automatic", records)] + ([("After review", reviewed)] if reviews else []):
        print(f"  {label}:")
        for row in summary_rows(recs):
            print("    ", row[0], f"({row[1]})", " | ".join(f"{d[:5]} {v}" for d, v in zip(DIMENSIONS, row[2:8]) if v))


# ---------- 7. CHECK ----------
def check(args):
    judge, judge_name = make_judge()
    print(f"Judge: {judge_name} ...")
    verdict = asyncio.run(judge.agenerate("Return score 2 and reason 'judge works'.", Verdict))
    print(f"OK - judge replied: score={verdict.score} reason={verdict.reason!r}")


def main():
    parser = argparse.ArgumentParser(description="PolicyPilot final evaluation (RAGAS + six dimensions)")
    parser.add_argument("step", choices=["collect", "score", "check", "report"])
    parser.add_argument("--only", help="comma-separated IDs, e.g. PP-001,PP-069")
    parser.add_argument("--limit", type=int, help="only the first N questions still to do")
    parser.add_argument("--redo", action="store_true", help="ask / score again even if already done")
    args = parser.parse_args()
    {"collect": collect, "score": score, "check": check, "report": lambda a: write_report(load_dataset())}[args.step](args)


if __name__ == "__main__":
    main()
