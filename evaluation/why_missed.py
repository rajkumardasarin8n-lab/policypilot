"""Why did a question miss its page? Shows the documents chosen, vector and keyword rankings separately,
and the chunks that actually sit on the expected page (to see whether the text was indexed at all).

    .venv\\Scripts\\python.exe -m evaluation.why_missed Q34 Q36             (golden set)
    .venv\\Scripts\\python.exe -m evaluation.why_missed PP-020 PP-040       (70-question dataset)
"""
import json
import os
import sys

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.retrieval.doc_filter import detect_documents
from policypilot.retrieval.retriever import keyword_search, rrf_merge, vector_search

load_dotenv()
ids = sys.argv[1:] or ["Q34", "Q36"]
gold = {q["id"]: q for q in json.load(open("data/eval/golden_set.json", encoding="utf-8"))}
if any(i.startswith("PP-") for i in ids):                       # questions from the 70-question dataset
    import openpyxl
    from evaluation.run_dataset import DATASET, SHEET, expected_pages
    for r in openpyxl.load_workbook(DATASET)[SHEET].iter_rows(min_row=2, values_only=True):
        if r and r[0]:
            gold[r[0]] = {"question": r[3], "pages": {f: sorted(p) for f, p in expected_pages(r[6], r[7]).items()}}

with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    file_of = {r["id"]: r["file_name"] for r in conn.execute("select id, file_name from documents").fetchall()}

    for qid in ids:
        q = gold[qid]
        found = detect_documents(conn, q["question"])
        doc_ids = found["document_ids"] if found else None
        text = found["search_text"] if found else q["question"]
        print("=" * 95)
        print(f"{qid}: {q['question']}")
        print(f"searched : {text}")
        print(f"expected : {q['pages']}")
        print(f"documents: {found['titles'] if found else 'ALL (no insurer named)'}")

        # Is the expected text indexed at all? Show every chunk that covers an expected page.
        print("\n  CHUNKS ON THE EXPECTED PAGES:")
        for f, pages in q["pages"].items():
            for p in pages:
                rows = conn.execute(
                    "select c.chunk_index, c.page_start, c.page_end, c.section_title, c.content from chunks c "
                    "join documents d on d.id = c.document_id where d.file_name = %s and c.page_start <= %s "
                    "and c.page_end >= %s order by c.chunk_index", (f, p, p)).fetchall()
                if not rows:
                    print(f"   {f} p{p}: NO CHUNK (page not indexed)")
                for c in rows:
                    print(f"   {f} p{c['page_start']}-{c['page_end']} chunk {c['chunk_index']} [{(c['section_title'] or '')[:40]}]"
                          f" | {' '.join(c['content'].split())[:110]}")

        def show(name, hits):
            print(f"\n  {name} top 10:")
            for i, h in enumerate(hits[:10], start=1):
                f = file_of[h["document_id"]]
                right = any(h["page_start"] <= p <= h["page_end"] for p in q["pages"].get(f, []))
                first = h["content"].splitlines()[0][:60]
                print(f"   {'>>' if right else '  '} #{i:<2} p{h['page_start']}-{h['page_end']} chunk {h['chunk_index']:<4} "
                      f"{h['token_count'] if 'token_count' in h else '':<4} | {first}")

        v = vector_search(conn, text, 20, None, doc_ids)
        k = keyword_search(conn, text, 20, None, doc_ids)
        show("VECTOR", v)
        show("KEYWORD", k)
        merged = rrf_merge(v, k, top_n=5)
        print("\n  HYBRID (RRF) top 5:")
        for i, h in enumerate(merged, start=1):
            f = file_of[h["document_id"]]
            right = any(h["page_start"] <= p <= h["page_end"] for p in q["pages"].get(f, []))
            print(f"   {'>>' if right else '  '} #{i} p{h['page_start']}-{h['page_end']} chunk {h['chunk_index']:<4} "
                  f"vector #{h['vector_rank'] or '-'}  keyword #{h['keyword_rank'] or '-'}")
    print("\n'>>' = a chunk that covers an expected page")
