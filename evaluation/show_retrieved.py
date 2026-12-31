"""Print the FULL TEXT of the chunks retrieved for a question (what the LLM actually received).

    .venv\\Scripts\\python.exe -m evaluation.show_retrieved PP-040 > pp040_chunks.txt
    .venv\\Scripts\\python.exe -m evaluation.show_retrieved "any question text"
No LLM call (free). Uses the same retrieve() as the app, plus the expected page's chunks for dataset IDs.
"""
import os
import sys

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.retrieval.retriever import retrieve

load_dotenv()
arg = " ".join(sys.argv[1:]) or "PP-040"
expected = {}
if arg.startswith("PP-"):
    import openpyxl
    from evaluation.run_dataset import DATASET, SHEET, expected_pages
    row = next(r for r in openpyxl.load_workbook(DATASET)[SHEET].iter_rows(min_row=2, values_only=True) if r[0] == arg)
    question, expected = row[3], expected_pages(row[6], row[7])
else:
    question = arg

with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    print(f"QUESTION: {question}\nEXPECTED: {expected or '-'}\n")
    chunks = retrieve(conn, question)
    for n, c in enumerate(chunks, start=1):
        file = conn.execute("select file_name from documents where id = %s", (c["document_id"],)).fetchone()["file_name"]
        print(f"===== [{n}] {file} p{c['page_start']}-{c['page_end']} chunk {c['chunk_index']} | {c['section_title']}")
        print(c["content"], "\n")
    for file, pages in expected.items():
        for p in pages:
            for c in conn.execute(
                    "select c.chunk_index, c.page_start, c.page_end, c.section_title, c.content from chunks c join documents d "
                    "on d.id = c.document_id where d.file_name = %s and c.page_start <= %s and c.page_end >= %s "
                    "order by c.chunk_index", (file, p, p)):
                print(f"----- EXPECTED PAGE: {file} p{c['page_start']}-{c['page_end']} chunk {c['chunk_index']} | {c['section_title']}")
                print(c["content"], "\n")
