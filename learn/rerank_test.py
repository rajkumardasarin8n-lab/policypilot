import os
import time

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.retrieval.retriever import retrieve

load_dotenv()

questions = [
    "What is the waiting period for pre-existing diseases?",
    "Is cataract treatment covered in the first year?",
    "What is the grace period for monthly premium payment?",
    "What is the air ambulance limit?",
]


def first_line(text: str) -> str:
    lines = text.splitlines()
    if lines[0].startswith("[continued]") and len(lines) > 1:
        return lines[1][:70]
    return lines[0][:70]


with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    retrieve(conn, "warm up", use_reranker=True)          # first call loads the reranker model (slow once), so timings below are fair

    for q in questions:
        start = time.time()
        results = retrieve(conn, q, top_n=5, use_reranker=True)
        seconds = time.time() - start

        print(f"\nQUESTION: {q}   ({seconds:.1f} s)")
        for i, h in enumerate(results, start=1):
            print(f"   {i}. chunk {h['chunk_index']:>3} | rerank {h['rerank_score']:.3f} | was hybrid #{h['hybrid_rank']:<2} | "
                  f"{h['section_title'][:28]:<28} | {first_line(h['content'])}")