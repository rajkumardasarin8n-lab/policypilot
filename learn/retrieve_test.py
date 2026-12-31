import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.retrieval.retriever import hybrid_search, keyword_search, vector_search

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
        return lines[1][:70]             # skip the [continued] title, show the real start
    return lines[0][:70]


with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    for q in questions:
        print("\nQUESTION:", q)
        print("   VECTOR  top 5 chunks:", [h["chunk_index"] for h in vector_search(conn, q, k=5)])
        print("   KEYWORD top 5 chunks:", [h["chunk_index"] for h in keyword_search(conn, q, k=5)])
        print("   HYBRID  (RRF) top 5:")
        for i, h in enumerate(hybrid_search(conn, q, top_n=5), start=1):
            v = h["vector_rank"] or "-"
            k = h["keyword_rank"] or "-"
            print(f"     {i}. chunk {h['chunk_index']:>3} | vector #{v:<2} keyword #{k:<2} | "
                  f"{h['section_title'][:28]:<28} | {first_line(h['content'])}")