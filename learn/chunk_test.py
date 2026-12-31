from pathlib import Path

from policypilot.ingest.parser import parse_pdf
from policypilot.ingest.cleaner import clean_pages
from policypilot.ingest.chunker import MAX_TOKENS, chunk_pages, is_main_heading
from policypilot.ingest.embedder import count_tokens

pdf = "data/raw/star_comprehensive_wording.pdf"

pages = clean_pages(parse_pdf(pdf))
chunks = chunk_pages(pages, count_tokens=count_tokens)   # real bge token counter

# 1. Write every chunk with a clear START line before it and an END line after it
lines = []
for c in chunks:
    text = c["text"]
    lines.append(
        f"########## START chunk {c['chunk_index']} | pages {c['page_start']}-{c['page_end']} | "
        f"{len(text)} characters | {count_tokens(text)} tokens | section: {c['section']}"
    )
    lines.append(text)
    lines.append(f"########## END chunk {c['chunk_index']}")
    lines.append("")
Path("learn/chunks_view.txt").write_text("\n".join(lines), encoding="utf-8")

# 2. Automatic checks
sizes = [len(c["text"]) for c in chunks]
all_chunk_text = "\n".join(c["text"] for c in chunks)
missing = [
    line.strip()
    for p in pages
    for line in p["text"].splitlines()
    if line.strip() and not is_main_heading(line) and line.strip() not in all_chunk_text
]

print("Total chunks    :", len(chunks))
print("Longest chunk   :", max(sizes), "characters")
print("Shortest chunk  :", min(sizes), "characters")
print("Most tokens     :", max(count_tokens(c["text"]) for c in chunks), "tokens (limit", MAX_TOKENS, ")")
print("Missing lines   :", len(missing))
for m in missing[:10]:
    print("   MISSING:", m)
print("Saved learn/chunks_view.txt")