"""Run the 70-question evaluation dataset through the RUNNING PolicyPilot API and save every answer.

1st terminal:  .venv\\Scripts\\python.exe -m uvicorn policypilot.api.main:app --reload
2nd terminal:  .venv\\Scripts\\python.exe -m evaluation.run_dataset
               .venv\\Scripts\\python.exe -m evaluation.run_dataset --only PP-001,PP-069     (a few questions)

Input : data/eval/PolicyPilot_RAG_Golden_Evaluation_Dataset.xlsx  (sheet "Golden Evaluation Set")
Output: data/eval/dataset_results_<date_time>.xlsx = your columns + PolicyPilot's answer, sources,
        automatic checks, and empty columns for the 6 manual scores from your Scoring Guide.

Automatic checks (a first filter; the final judgement is the manual scoring):
  File hit : a cited source is one of the expected PDFs                     (positive tests)
  Page hit : a cited source covers one of the expected pages                (positive tests)
  Behaviour: positive -> should be "answered"; negative -> "not_found" or "clarify" is OK,
             "answered" needs review (it may be a correct refusal written in words, or an invented answer)
"""
import argparse
import re
import time
from datetime import datetime
from pathlib import Path

import openpyxl
import requests
from openpyxl.styles import Alignment, Font, PatternFill

API = "http://127.0.0.1:8000"
DATASET = Path("data/eval/PolicyPilot_RAG_Golden_Evaluation_Dataset.xlsx")
SHEET = "Golden Evaluation Set"
MANUAL_SCORES = ["Retrieval (0-2)", "Faithfulness (0-2)", "Completeness (0-2)",
                 "Citation (0-2)", "Abstention/Clarify (0-2)", "Isolation (0-2)", "Reviewer notes"]


def expected_pages(files_cell, pages_cell) -> dict[str, set[int]]:
    """"a.pdf; b.pdf" + "1; 5" -> {"a.pdf": {1}, "b.pdf": {5}}.  "1 (each)" -> page 1 in every file.
    Text without numbers ("Not present", "N/A") -> no expected pages."""
    files = [f.strip() for f in str(files_cell or "").split(";") if f.strip().endswith(".pdf")]
    pages_text = str(pages_cell or "")
    parts = [pages_text] * len(files) if "each" in pages_text else [p.strip() for p in pages_text.split(";")]
    return {f: {int(n) for n in re.findall(r"\d+", parts[i])} if i < len(parts) else set()
            for i, f in enumerate(files)}


def ask(question: str) -> dict:
    try:
        r = requests.post(f"{API}/ask", json={"question": question, "use_cache": False}, timeout=180)   # always live (D70)
        return r.json() if r.status_code == 200 else {"status": f"error {r.status_code}", "answer": r.text[:500], "sources": []}
    except requests.exceptions.RequestException as e:
        return {"status": "error", "answer": f"API not reachable: {e}", "sources": []}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma-separated IDs, e.g. PP-001,PP-069")
    args = parser.parse_args()
    only = set(args.only.split(",")) if args.only else None

    if requests.get(f"{API}/health", timeout=5).status_code != 200:
        raise SystemExit("API is not running. Start uvicorn in the other terminal first.")

    rows = list(openpyxl.load_workbook(DATASET)[SHEET].iter_rows(values_only=True))
    header, data = list(rows[0]), [r for r in rows[1:] if r and r[0]]
    col = {name: i for i, name in enumerate(header)}
    if only:
        data = [r for r in data if r[0] in only]

    out = openpyxl.Workbook()
    ws = out.active
    ws.title = "Results"
    ws.append(header + ["PolicyPilot answer", "Status", "Sources (file p.N - section)", "Retrieved chunks (all given to LLM)", "LLM", "Time (s)",
                        "File hit", "Page hit", "Behaviour check"] + MANUAL_SCORES)

    counts = {"positive": 0, "file": 0, "page": 0, "behaviour_ok": 0, "review": 0}
    for n, row in enumerate(data, start=1):
        qid, test_type, question = row[col["ID"]], str(row[col["Test Type"]]), row[col["Question"]]
        positive = test_type.lower().startswith("positive")
        started = time.perf_counter()
        result = ask(question)
        seconds = round(time.perf_counter() - started, 1)
        sources = result.get("sources", [])
        status = result.get("status", "")

        expected = expected_pages(row[col["Source PDF"]], row[col["PDF Page(s)"]])
        cited_files = {s.get("file_name") for s in sources}
        file_hit = page_hit = ""
        if positive:
            counts["positive"] += 1
            file_hit = "YES" if cited_files & set(expected) else "NO"
            page_hit = "YES" if any(s.get("file_name") in expected and
                                    any(s["page_start"] <= p <= s["page_end"] for p in expected[s["file_name"]])
                                    for s in sources) else "NO"
            counts["file"] += file_hit == "YES"
            counts["page"] += page_hit == "YES"
            behaviour = "OK" if status == "answered" else "REVIEW"
        else:
            behaviour = "OK" if status in ("not_found", "clarify", "out_of_scope") else "REVIEW"
        counts["behaviour_ok"] += behaviour == "OK"
        counts["review"] += behaviour == "REVIEW"

        source_text = "\n".join(f"[{s['number']}] {s.get('file_name')} p.{s['page_start']}"
                                f"{'' if s['page_start'] == s['page_end'] else '-' + str(s['page_end'])} - {s.get('section') or ''}"
                                for s in sources)
        retrieved_text = "\n".join(f"[{c['number']}] {c.get('file_name')} p.{c['page_start']}"
                                   f"{'' if c['page_start'] == c['page_end'] else '-' + str(c['page_end'])} - {c.get('section') or ''}"
                                   for c in result.get("retrieved", []))
        ws.append(list(row) + [result.get("answer", ""), status, source_text, retrieved_text, result.get("llm") or "", seconds,
                               file_hit, page_hit, behaviour] + [""] * len(MANUAL_SCORES))
        print(f"{n:>2}/{len(data)} {qid} {status:<10} file={file_hit or '-':<3} page={page_hit or '-':<3} "
              f"behaviour={behaviour:<6} {seconds:>5}s  {question[:60]}")
        time.sleep(4)   # stay under Gemini's free per-minute limit, so Groq is only a real fallback (D67)

    # readable layout: wrap text, widths, colours for the check columns
    widths = {"Question": 45, "Expected Answer / Ground Truth": 60, "PolicyPilot answer": 70,
              "Sources (file p.N - section)": 55, "Retrieved chunks (all given to LLM)": 55, "Expected System Behaviour": 40}
    for i, cell in enumerate(ws[1], start=1):
        cell.font = Font(bold=True)
        ws.column_dimensions[cell.column_letter].width = widths.get(cell.value, 14)
    green, red = PatternFill("solid", fgColor="C6EFCE"), PatternFill("solid", fgColor="FFC7CE")
    for r in ws.iter_rows(min_row=2):
        for cell in r:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if cell.value in ("YES", "OK"):
                cell.fill = green
            elif cell.value in ("NO", "REVIEW"):
                cell.fill = red
    ws.freeze_panes = "E2"

    path = DATASET.parent / f"dataset_results_{datetime.now():%Y%m%d_%H%M}.xlsx"
    out.save(path)
    p = counts["positive"]
    print(f"\nPositive questions: file hit {counts['file']}/{p}, page hit {counts['page']}/{p}")
    print(f"Behaviour OK: {counts['behaviour_ok']}/{len(data)}   needs review: {counts['review']}")
    print(f"Saved: {path}")


if __name__ == "__main__":
    main()
