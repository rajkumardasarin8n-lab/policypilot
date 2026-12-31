"""Download every PDF listed in data/manifest.csv into data/raw/ and count pages.

Run from the project root:
    pip install requests pypdf
    python scripts/download_docs.py
"""
import csv
from pathlib import Path

import requests
from pypdf import PdfReader

MANIFEST = Path("data/manifest.csv")
RAW_DIR = Path("data/raw")
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def count_pages(path: Path) -> int:
    try:
        return len(PdfReader(path).pages)
    except Exception:
        return 0


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    total_pages = 0
    failed = []

    with MANIFEST.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    for row in rows:
        target = RAW_DIR / row["file_name"]

        if not target.exists():
            try:
                resp = requests.get(row["source_url"], headers=HEADERS, timeout=60)
                resp.raise_for_status()
                if not resp.content.startswith(b"%PDF"):
                    raise ValueError("response is not a PDF")
                target.write_bytes(resp.content)
            except Exception as e:
                failed.append((row["file_name"], str(e)))
                print(f"FAILED  {row['file_name']}: {e}")
                continue

        pages = count_pages(target)
        total_pages += pages
        print(f"OK      {row['file_name']:50} {pages:>4} pages")

    print(f"\nDownloaded {len(rows) - len(failed)}/{len(rows)} files, {total_pages} pages in total")
    if failed:
        print("Failed files (download these by hand from the source_url in the manifest):")
        for name, err in failed:
            print(f"  - {name}: {err}")


if __name__ == "__main__":
    main()
