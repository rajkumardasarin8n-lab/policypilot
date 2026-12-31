import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.ingest.parser import parse_pdf
from policypilot.ingest.cleaner import clean_pages
from policypilot.ingest.chunker import chunk_pages
from policypilot.ingest.embedder import MODEL_NAME, count_tokens, embed_chunks, embed_query
from policypilot.ingest.store import get_document, save_chunks

load_dotenv()
FILE = "star_comprehensive_wording.pdf"

with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    # 1. Find the document row that seed_documents.py created
    doc = get_document(conn, FILE)
    if doc is None:
        raise SystemExit(f"No row in documents for {FILE}. Run seed_documents.py first.")
    print("Document        :", doc["title"])

    # 2. Parse -> clean -> chunk -> embed
    chunks = chunk_pages(clean_pages(parse_pdf(f"data/raw/{FILE}")), count_tokens=count_tokens)
    embed_chunks(chunks, doc["title"])

    # 3. Save to Supabase
    saved = save_chunks(conn, doc, chunks, MODEL_NAME, count_tokens)
    print("Chunks saved    :", saved)

    # 4. Check what is really in the database
    check = conn.execute(
        "select count(*) as total, count(embedding) as with_vector, max(token_count) as max_tokens "
        "from chunks where document_id = %s", (doc["id"],),
    ).fetchone()
    status = conn.execute("select status from documents where id = %s", (doc["id"],)).fetchone()
    print("Rows in table   :", check["total"])
    print("Rows with vector:", check["with_vector"])
    print("Max tokens      :", check["max_tokens"])
    print("Document status :", status["status"])

    # 5. Preview 1: KEYWORD search (the 'fts' column) for the word cataract
    print("\nKEYWORD search 'cataract':")
    rows = conn.execute(
        "select chunk_index, section_title, ts_rank(fts, q) as rank "
        "from chunks, websearch_to_tsquery('english', %s) as q "
        "where fts @@ q and document_id = %s order by rank desc limit 3",
        ("cataract", doc["id"]),
    ).fetchall()
    for r in rows:
        print(f"   {r['rank']:.3f} | chunk {r['chunk_index']} | {r['section_title']}")

    # 6. Preview 2: VECTOR search inside the database (should match the embed_test results)
    question = "Is cataract treatment covered in the first year?"
    qv = str(embed_query(question))
    print("\nVECTOR search:", question)
    rows = conn.execute(
        "select chunk_index, section_title, 1 - (embedding <=> %s::vector) as score "
        "from chunks where document_id = %s order by embedding <=> %s::vector limit 3",
        (qv, doc["id"], qv),
    ).fetchall()
    for r in rows:
        print(f"   {r['score']:.3f} | chunk {r['chunk_index']} | {r['section_title']}")