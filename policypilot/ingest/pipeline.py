"""Indexing pipeline: index every 'pending' document from the documents table.

Run from the project folder:
    .venv\\Scripts\\python.exe -m policypilot.ingest.pipeline --limit 3      (try 3 documents first)
    .venv\\Scripts\\python.exe -m policypilot.ingest.pipeline                (all pending documents)
"""
import argparse
import hashlib
import os
import tempfile
import time
from pathlib import Path

import boto3
import psycopg
from botocore.config import Config
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.ingest.parser import parse_pdf
from policypilot.ingest.cleaner import clean_pages
from policypilot.ingest.chunker import chunk_pages
from policypilot.ingest.embedder import MODEL_NAME, count_tokens, embed_chunks
from policypilot.ingest.store import save_chunks
from policypilot.ingest.identity import extract_identity, save_identity

MIN_TEXT_PER_PAGE = 50        # a page with fewer characters than this has no text layer (scanned image)
SCANNED_SHARE = 0.5           # more than half the pages without text -> treat the PDF as scanned (needs OCR)


class NeedsOCR(Exception):
    """The PDF is scanned: pypdf finds no text. Handled later by a separate OCR step."""


def s3_client():
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ["S3_REGION"],
        aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
        config=Config(s3={"addressing_style": "path"}),
    )


def set_status(conn, doc_id, status: str, error: str | None = None):
    conn.execute("update documents set status = %s, error_message = %s where id = %s",
                 (status, error[:1000] if error else None, doc_id))


def index_one(conn, s3, bucket: str, doc: dict) -> dict:
    """Download -> check -> parse -> clean -> chunk -> embed -> store, for ONE document."""
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / doc["file_name"]
        s3.download_file(bucket, doc["storage_path"], str(local))          # 1. download from the bucket

        # 2. the file must be exactly the one we registered (same SHA-256 as in documents.file_hash)
        if hashlib.sha256(local.read_bytes()).hexdigest() != doc["file_hash"]:
            raise ValueError("file in the bucket does not match file_hash (changed or corrupted)")

        pages = parse_pdf(str(local))                                        # 3. parse

    # 4. scanned check: pages with (almost) no text
    empty = [p["page"] for p in pages if len(p["text"].strip()) < MIN_TEXT_PER_PAGE]
    if len(empty) > len(pages) * SCANNED_SHARE:
        raise NeedsOCR(f"needs_ocr: {len(empty)} of {len(pages)} pages have no text layer")

    chunks = chunk_pages(clean_pages(pages), count_tokens=count_tokens)     # 5. clean + chunk
    if not chunks:
        raise ValueError("no chunks produced")
    embed_chunks(chunks, doc["title"])                                       # 6. embed
    saved = save_chunks(conn, doc, chunks, MODEL_NAME, count_tokens)         # 7. store + status 'indexed'
    save_identity(conn, doc["id"], extract_identity(" ".join(p["text"] for p in pages)))   # 8. UIN + product code (D65)
    return {"pages": len(pages), "chunks": saved, "empty_pages": empty,
            "max_tokens": max(count_tokens(c["text"]) for c in chunks)}


def run(limit: int | None = None):
    load_dotenv()
    s3, bucket = s3_client(), os.environ["S3_BUCKET"]

    # autocommit: every status update is saved at once; save_chunks still uses its own transaction
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=True) as conn:
        run_id = conn.execute("insert into ingestion_runs default values returning id").fetchone()["id"]

        docs = conn.execute(
            "select id, title, file_name, file_hash, storage_path, policy_type, access_level "
            "from documents where status = 'pending' order by file_name"
            + (" limit %s" if limit else ""),
            (limit,) if limit else None,
        ).fetchall()
        print(f"Run {run_id}: {len(docs)} pending document(s)\n")

        indexed = skipped = failed = total_chunks = 0
        for number, doc in enumerate(docs, start=1):
            print(f"[{number}/{len(docs)}] {doc['file_name']}")
            set_status(conn, doc["id"], "processing")
            start = time.time()
            try:
                result = index_one(conn, s3, bucket, doc)
                indexed += 1
                total_chunks += result["chunks"]
                note = f" | {len(result['empty_pages'])} page(s) without text" if result["empty_pages"] else ""
                print(f"    OK      {result['pages']} pages -> {result['chunks']} chunks, "
                      f"max {result['max_tokens']} tokens, {time.time() - start:.0f} s{note}")
            except NeedsOCR as e:
                skipped += 1
                set_status(conn, doc["id"], "failed", str(e))
                print(f"    SKIPPED {e}")
            except Exception as e:                       # one bad document must not stop the whole run
                failed += 1
                set_status(conn, doc["id"], "failed", f"{type(e).__name__}: {e}")
                print(f"    FAILED  {type(e).__name__}: {e}")

        conn.execute(
            "update ingestion_runs set finished_at = now(), status = %s, documents_seen = %s, "
            "documents_indexed = %s, documents_skipped = %s, chunks_created = %s, error_message = %s "
            "where id = %s",
            ("succeeded" if failed == 0 else "failed", len(docs), indexed, skipped, total_chunks,
             f"{failed} document(s) failed" if failed else None, run_id),
        )
        print(f"\nDone: {indexed} indexed, {skipped} skipped (need OCR), {failed} failed, {total_chunks} chunks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Index pending documents")
    parser.add_argument("--limit", type=int, help="only process this many documents (for testing)")
    run(parser.parse_args().limit)