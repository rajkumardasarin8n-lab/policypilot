"""Evaluate PolicyPilot on the golden set (data/eval/golden_set.json).

    .venv\\Scripts\\python.exe -m evaluation.golden_eval              (retrieval only, fast, no Gemini calls)
    .venv\\Scripts\\python.exe -m evaluation.golden_eval --answers    (also answers: 43 Gemini calls, a few minutes)

Retrieval metrics (per question, top 5 chunks + neighbour pages):
  doc hit   : at least one chunk from an expected document
  page hit  : at least one chunk from an expected document that covers an expected page
              (our "context recall": did we hand the LLM the page that holds the answer?)
Answer metrics (--answers):
  correct   : the answer contains every key fact (e.g. "36 months"), or says "couldn't find" when it should
  cited     : one of the answer's sources is an expected page
Results are also saved to data/eval/results_<date-time>.csv so runs can be compared.
"""
import csv
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.retrieval.retriever import retrieve

load_dotenv()
WITH_ANSWERS = "--answers" in sys.argv
if WITH_ANSWERS:
    from policypilot.graph.answer_graph import NOT_FOUND, ask


def norm(text: str) -> str:
    """Compare facts loosely: 'Rs.5,000/-' == '5000', '36 Months' == '36 months', '30-day' == '30 days'."""
    text = re.sub(r"\b(day|month|year|hour)s\b", r"\1", text.lower())    # plural -> singular
    text = re.sub(r"\s*\b(percent|per cent)\b", "%", text)               # "50 percent" == "50%" (D71)
    return re.sub(r"(rs\.?|₹|inr|/-|[\s,\-\u2010\u2011\u2012\u2013\u2014])", "", text)   # incl. Unicode hyphens/dashes


def covers(file_name, page_start, page_end, q) -> bool:
    """Does this chunk come from an expected document AND cover one of that document's expected pages?
    (pages are listed per file: the same clause can be on page 8 of the wording and page 8 of the prospectus)"""
    return any(page_start <= p <= page_end for p in q["pages"].get(file_name, []))


gold = json.load(open("data/eval/golden_set.json", encoding="utf-8"))
rows = []

with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    file_of = {r["id"]: r["file_name"] for r in conn.execute("select id, file_name from documents").fetchall()}

    for q in gold:
        hits = retrieve(conn, q["question"], top_n=5)
        files = [file_of[h["document_id"]] for h in hits]
        expects_doc = bool(q["files"])
        if q["files"] == ["*"]:
            doc_hit = page_hit = bool(hits)
            first = 1 if hits else None
        else:
            doc_hit = any(f in q["files"] for f in files) if expects_doc else None
            page_ranks = [i for i, (h, f) in enumerate(zip(hits, files), 1) if covers(f, h["page_start"], h["page_end"], q)]
            page_hit = bool(page_ranks) if expects_doc else None
            first = page_ranks[0] if page_ranks else None

        row = {"id": q["id"], "type": q["type"], "question": q["question"],
               "doc_hit": doc_hit, "page_hit": page_hit, "page_rank": first,
               "retrieved": "; ".join(f"{f}:p{h['page_start']}" for h, f in zip(hits, files))}

        if WITH_ANSWERS:
            for attempt in range(2):                      # one retry if Gemini's free tier says "too many requests"
                try:
                    result = ask(q["question"])
                    break
                except Exception as e:
                    if attempt == 1:
                        raise
                    print(f"   (Gemini error: {type(e).__name__}; waiting 30 s and retrying)")
                    time.sleep(30)
            answer = result["answer"]
            if q["type"] == "not_in_docs":
                correct = norm(NOT_FOUND) in norm(answer)
            else:
                correct = all(any(norm(alt) in norm(answer) for alt in group) for group in q["must"])
            cited = (any(covers(s["file_name"], s["page_start"], s["page_end"], q) for s in result["sources"])
                     if expects_doc and q["files"] != ["*"] else None)
            row.update(correct=correct, cited=cited, answer=answer.replace("\n", " "))
            time.sleep(4)   # stay under Gemini's free per-minute limit (D67)

        rows.append(row)
        mark = lambda v: "-" if v is None else ("ok" if v else "XX")
        line = f"{q['id']} {q['type']:<11} doc {mark(doc_hit):<2} page {mark(page_hit):<2} rank {first or '-'}"
        if WITH_ANSWERS:
            line += f" | answer {mark(row['correct']):<2} cited {mark(row['cited'])}"
        print(line + f" | {q['question'][:70]}")

# ---------- summary ----------
def rate(key, subset):
    vals = [r[key] for r in subset if r.get(key) is not None]
    return f"{sum(vals)}/{len(vals)}" if vals else "-"

print("\n" + "=" * 90)
print(f"{'type':<12} {'n':>3}  {'doc hit':>8} {'page hit':>9}" + (f" {'correct':>8} {'cited':>6}" if WITH_ANSWERS else ""))
by_type = defaultdict(list)
for r in rows:
    by_type[r["type"]].append(r)
for t, subset in sorted(by_type.items()) + [("ALL", rows)]:
    line = f"{t:<12} {len(subset):>3}  {rate('doc_hit', subset):>8} {rate('page_hit', subset):>9}"
    if WITH_ANSWERS:
        line += f" {rate('correct', subset):>8} {rate('cited', subset):>6}"
    print(line)

os.makedirs("data/eval", exist_ok=True)
out = f"data/eval/results_{datetime.now():%Y%m%d_%H%M}{'_answers' if WITH_ANSWERS else ''}.csv"
with open(out, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
print(f"\nSaved {out}")
