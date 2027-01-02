"""Prove the ONNX engine gives the same vectors as PyTorch before switching (D88). Runs on the laptop; no AI calls.

    .venv\\Scripts\\python.exe -m evaluation.compare_embeddings               (fp32 ONNX, 200 stored chunks)
    .venv\\Scripts\\python.exe -m evaluation.compare_embeddings --quantized   (also test the smaller 8-bit file)

Three checks, all as cosine similarity (1.0 = identical direction):
  1. Questions   - 113 real questions (golden set + 70-question dataset), PyTorch vs ONNX.
  2. Chunks      - ONNX vectors of stored chunks vs the vectors SAVED in Supabase (made by PyTorch at indexing).
  3. Baseline    - PyTorch on the same chunk text vs the saved vectors (shows the rebuilt chunk text is exact).
PASS = the lowest similarity is at least 0.995 in checks 1 and 2. Then run the golden set with EMBED_ENGINE=onnx:
retrieval must stay 41/41 page hits.
"""
import argparse
import json
import math
import os

import openpyxl
import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from evaluation.run_dataset import DATASET, SHEET
from policypilot.ingest.embedder import QUERY_PREFIX, OnnxEngine, TorchEngine

load_dotenv()
PASS_AT = 0.995


def cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def questions() -> list[str]:
    gold = json.load(open("data/eval/golden_set.json", encoding="utf-8"))
    gold = gold if isinstance(gold, list) else gold.get("questions", [])
    rows = list(openpyxl.load_workbook(DATASET, read_only=True)[SHEET].iter_rows(values_only=True))[1:]
    return [q["question"] for q in gold] + [str(r[3]) for r in rows if r and r[3]]


def stored_chunks(limit: int) -> list[dict]:
    """A repeatable sample (same chunks every run) with the exact text that was embedded at indexing."""
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        rows = conn.execute(
            "select d.title, coalesce(c.section_title, '') as section, c.content, c.embedding::text as vec "
            "from chunks c join documents d on d.id = c.document_id "
            "order by md5(c.id::text) limit %s", (limit,)).fetchall()
    return [{"text": f"{r['title']} | {r['section']}\n{r['content']}", "saved": json.loads(r["vec"])} for r in rows]


def summary(label: str, sims: list[float]) -> bool:
    low, mean = min(sims), sum(sims) / len(sims)
    ok = low >= PASS_AT
    print(f"  {label:<42} n={len(sims):<4} lowest={low:.5f}  average={mean:.5f}  {'PASS' if ok else 'CHECK'}")
    return ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chunks", type=int, default=200)
    parser.add_argument("--quantized", action="store_true", help="also test fastembed's 8-bit ONNX file")
    args = parser.parse_args()

    qs = [QUERY_PREFIX + q for q in questions()]
    chunks = stored_chunks(args.chunks)
    texts, saved = [c["text"] for c in chunks], [c["saved"] for c in chunks]
    print(f"{len(qs)} questions, {len(chunks)} stored chunks\n")

    print("Loading PyTorch engine ...")
    torch = TorchEngine()
    torch_q, torch_c = torch.embed(qs), torch.embed(texts)
    print("Baseline (is the rebuilt chunk text exact?)")
    summary("PyTorch now vs vectors saved in Supabase", [cosine(a, b) for a, b in zip(torch_c, saved)])

    results = {}
    for variant in (["fp32", "quantized"] if args.quantized else ["fp32"]):
        print(f"\nONNX {variant} ...")
        onnx = OnnxEngine(variant)
        onnx_q, onnx_c = onnx.embed(qs), onnx.embed(texts)
        ok_q = summary("1. questions: ONNX vs PyTorch", [cosine(a, b) for a, b in zip(onnx_q, torch_q)])
        ok_c = summary("2. chunks: ONNX vs saved in Supabase", [cosine(a, b) for a, b in zip(onnx_c, saved)])
        results[variant] = ok_q and ok_c

    print()
    for variant, ok in results.items():
        print(f"ONNX {variant}: {'PASS - same vectors, safe to switch' if ok else 'CHECK - send these numbers'}")
    if results.get("fp32"):
        print("Next: set EMBED_ENGINE=onnx and run the golden set (retrieval must stay 41/41).")


if __name__ == "__main__":
    main()
