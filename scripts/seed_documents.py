import csv, hashlib, os, re
from pathlib import Path

import boto3, psycopg
from botocore.config import Config
from dotenv import load_dotenv
from pypdf import PdfReader

load_dotenv()

# Connect to the bucket (S3 language)
s3 = boto3.client(
    "s3",
    endpoint_url=os.environ["S3_ENDPOINT"],
    region_name=os.environ["S3_REGION"],
    aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
    config=Config(s3={"addressing_style": "path"}),
)
bucket = os.environ["S3_BUCKET"]


def slug(text: str) -> str:
    # "Star Health" -> "star-health" (safe folder name)
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# Read the manifest (the list of PDFs and their details)
with open("data/manifest.csv", newline="", encoding="utf-8") as f:
    rows = list(csv.DictReader(f))

with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    for row in rows:
        path = Path("data/raw") / row["file_name"]
        file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        key = f"{row['policy_type']}/{slug(row['insurer'])}/{row['file_name']}"
        eff = row["effective_date"] if len(row["effective_date"]) == 10 else None

        # 1. upload the PDF to the bucket
        s3.upload_file(str(path), bucket, key)

        # 2. add the insurer (or reuse it if it already exists) and get its id
        insurer_id = conn.execute(
            "insert into insurers (name) values (%s) "
            "on conflict (name) do update set name = excluded.name returning id",
            (row["insurer"],),
        ).fetchone()[0]

        # 3. add the document row with status 'pending'
        conn.execute(
            "insert into documents (insurer_id, title, doc_type, policy_type, version, effective_date, "
            "source_url, file_name, file_hash, page_count, storage_path, status) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending') "
            "on conflict (file_hash) do nothing",
            (insurer_id, row["title"], row["doc_type"], row["policy_type"], row["version"] or None,
             eff, row["source_url"], row["file_name"], file_hash, len(PdfReader(path).pages), key),
        )
        print("OK", key)

print(f"Done: {len(rows)} documents")