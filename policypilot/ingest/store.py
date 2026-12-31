import hashlib
import json

INSERT_CHUNK = """
    insert into chunks (document_id, chunk_index, content, content_hash, token_count,
                        page_start, page_end, section_title, element_type,
                        policy_type, access_level, embedding, embedding_model, metadata)
    values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s, %s)
"""


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def get_document(conn, file_name: str) -> dict | None:
    """Find the document row (created earlier by seed_documents.py) by its file name."""
    return conn.execute(
        "select id, title, policy_type, access_level, storage_path from documents where file_name = %s",
        (file_name,),
    ).fetchone()


def save_chunks(conn, document: dict, chunks: list[dict], model_name: str, count_tokens) -> int:
    """Replace all chunks of ONE document and mark the document 'indexed'.
    Everything happens in one transaction: either all of it is saved, or nothing is."""
    rows = []
    for c in chunks:
        rows.append((
            document["id"],
            c["chunk_index"],
            c["text"],                       # stored WITHOUT the "policy | section" header
            sha256(c["text"]),
            count_tokens(c["text"]),
            c["page_start"],
            c["page_end"],
            c["section"],
            "text",                          # tables will get 'table' later
            document["policy_type"],         # copied so search can filter without a join
            document["access_level"],
            str(c["embedding"]),             # "[0.01, -0.2, ...]" -> pgvector reads this text
            model_name,
            json.dumps({"parser": "pypdf"}),
        ))

    with conn.transaction():
        # Re-running is safe: old chunks of this document are removed first
        conn.execute("delete from chunks where document_id = %s", (document["id"],))
        with conn.cursor() as cur:
            cur.executemany(INSERT_CHUNK, rows)
        conn.execute(
            "update documents set status = 'indexed', indexed_at = now(), error_message = null where id = %s",
            (document["id"],),
        )
    return len(rows)