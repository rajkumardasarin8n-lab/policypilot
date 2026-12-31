import os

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
    return text.splitlines()[0][:75]


with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    for q in questions:
        results = retrieve(conn, q, top_n=5)          # hybrid search + neighbour expansion (reranker off)
        print(f"\nQUESTION: {q}   ({len(results)} chunks)")
        for h in results:
            if h.get("added_for") is not None:
                label = f"ADDED (start of clause for chunk {h['added_for']})"
            else:
                label = f"hybrid #{h['hybrid_rank']}"
            print(f"   chunk {h['chunk_index']:>3} | {label:<38} | {first_line(h['content'])}")