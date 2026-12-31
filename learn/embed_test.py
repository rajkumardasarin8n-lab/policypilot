import time

from policypilot.ingest.parser import parse_pdf
from policypilot.ingest.cleaner import clean_pages
from policypilot.ingest.chunker import chunk_pages
from policypilot.ingest.embedder import (
    MAX_TOKENS, build_embedding_text, count_tokens, embed_chunks, embed_query,
)

pdf = "data/raw/star_comprehensive_wording.pdf"
doc_title = "Star Comprehensive Insurance Policy"

chunks = chunk_pages(clean_pages(parse_pdf(pdf)), count_tokens=count_tokens)

# 1. Embed all chunks and time it
start = time.time()
embed_chunks(chunks, doc_title)
seconds = time.time() - start

print("Chunks embedded :", len(chunks))
print("Numbers per chunk:", len(chunks[0]["embedding"]))
print("Time taken      :", round(seconds, 1), "seconds")
print("First 5 numbers of chunk 0:", [round(x, 4) for x in chunks[0]["embedding"][:5]])

# 2. Token check: anything above 512 tokens gets cut off by the model
tokens = [count_tokens(build_embedding_text(c, doc_title)) for c in chunks]
print("Largest chunk   :", max(tokens), "tokens (limit", MAX_TOKENS, ")")
too_long = [(c["chunk_index"], t) for c, t in zip(chunks, tokens) if t > MAX_TOKENS]
print("Chunks over limit:", too_long if too_long else "none")

# 3. Mini search: does a question find the right chunk?
questions = [
    "What is the waiting period for pre-existing diseases?",
    "Is cataract treatment covered in the first year?",
    "What is the grace period for monthly premium payment?",
    "What is the air ambulance limit?",
]
for q in questions:
    qv = embed_query(q)
    scored = []
    for c in chunks:
        score = sum(a * b for a, b in zip(qv, c["embedding"]))   # dot product = cosine similarity
        scored.append((score, c))
    scored.sort(key=lambda pair: pair[0], reverse=True)

    print("\nQUESTION:", q)
    for score, c in scored[:3]:
        first_line = c["text"].splitlines()[0][:80]
        print(f"   {score:.3f} | chunk {c['chunk_index']} | {c['section'][:30]} | {first_line}")