"""Find a document's identity in its text: UIN (IRDAI product number, includes the version) and product code.

Why: two documents can have the same product name but different versions (HDFC Life Supreme Plus bond
101N189V03 vs CIS 101N189V04). Without the UIN the answer step cannot tell them apart.

Matched by the SHAPE of the number, not by its label, because labels are broken in some PDFs
("UIN: my: Optima Secure - HDFHLIP25041V062425", "Produce Code: 3003").
  Health   : ADIHLIP20170V011920   = 3 letters (insurer) + 4 letters + 5 digits + V + 6 digits
  Motor    : IRDAN115RP0013V01200203
  Life     : 101N189V04            = 3 digits + N/L + 3 digits + V + 2 digits (riders use "B" and are skipped)
The most frequent match wins (rider UINs or old versions appear only once or twice).

Backfill documents that are already indexed (run once after 003_document_identity.sql):
    .venv\\Scripts\\python.exe -m policypilot.ingest.identity
"""
import os
import re
from collections import Counter

UIN = re.compile(r"\b([A-Z]{3}[A-Z]{4}\d{5}V\d{6}|IRDAN\d{3}[A-Z]{2}\d{4}V\d{8}|\d{3}[NL]\d{3}V\d{2})\b")
PRODUCT_CODE = re.compile(r"Produc[te]\s+Code\s*[:\-]?\s*(\d{3,5}(?:/[A-Z])?)")


def extract_identity(text: str) -> dict:
    """{"uin": "...", "product_code": "..."}; a value is None when the document has none."""
    uins = Counter(UIN.findall(text))
    codes = Counter(PRODUCT_CODE.findall(text))
    return {"uin": uins.most_common(1)[0][0] if uins else None,
            "product_code": codes.most_common(1)[0][0] if codes else None}


def save_identity(conn, document_id, identity: dict):
    conn.execute("update documents set uin = %s, product_code = %s where id = %s",
                 (identity["uin"], identity["product_code"], document_id))


def backfill(raw_dir: str = "data/raw"):
    """Read each indexed document's ORIGINAL PDF from data/raw (the cleaner removes repeated headers/footers,
    and the UIN often sits there, so the stored chunks are not enough). Falls back to the chunks if the PDF
    is not found locally."""
    from pathlib import Path

    import psycopg
    from dotenv import load_dotenv
    from psycopg.rows import dict_row

    from policypilot.ingest.parser import parse_pdf
    load_dotenv()
    pdfs = {p.name: p for p in Path(raw_dir).rglob("*.pdf")}
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=True) as conn:
        docs = conn.execute("select id, file_name from documents where status = 'indexed' order by file_name").fetchall()
        for d in docs:
            if d["file_name"] in pdfs:
                text, source = " ".join(p["text"] for p in parse_pdf(str(pdfs[d["file_name"]]))), "pdf"
            else:
                text, source = " ".join(r["content"] for r in conn.execute(
                    "select content from chunks where document_id = %s order by chunk_index", (d["id"],))), "chunks"
            identity = extract_identity(text)
            save_identity(conn, d["id"], identity)
            print(f"{d['file_name']:<50} UIN={identity['uin'] or '-':<26} code={identity['product_code'] or '-':<7} (from {source})")
        print(f"\n{len(docs)} documents updated")


if __name__ == "__main__":
    backfill()