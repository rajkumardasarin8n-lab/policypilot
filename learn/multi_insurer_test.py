"""Do the retrieved chunks come from the RIGHT insurer's document?

    .venv\\Scripts\\python.exe -m learn.multi_insurer_test              (retrieval only, fast)
    .venv\\Scripts\\python.exe -m learn.multi_insurer_test --answers    (also ask Gemini: 12 calls)
    .venv\\Scripts\\python.exe -m learn.multi_insurer_test --no-filter  (old behaviour, to compare)
"""
import os
import sys

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.retrieval.doc_filter import detect_documents
from policypilot.retrieval.retriever import retrieve

load_dotenv()

# question -> the document(s) the answer must come from
TESTS = [
    ("What is the cataract limit in ICICI Lombard Arogya Sanjeevani policy?",
     ["icici_lombard_arogya_sanjeevani.pdf"]),
    ("What is the room rent limit in Go Digit Arogya Sanjeevani?",
     ["go_digit_arogya_sanjeevani.pdf"]),
    ("What is the co-payment in National Insurance Arogya Sanjeevani?",
     ["national_arogya_sanjeevani.pdf"]),
    ("What is the waiting period for pre-existing diseases in HDFC ERGO Optima Secure?",
     ["hdfc_ergo_optima_secure_wording.pdf"]),
    ("Does Care Supreme cover air ambulance?",
     ["care_supreme_terms.pdf"]),
    ("What is the waiting period for maternity in Star Health Assure?",
     ["star_health_assure_wording.pdf"]),
    ("What is the grace period in Star Comprehensive policy?",
     ["star_comprehensive_wording.pdf", "star_comprehensive_prospectus.pdf"]),
    ("What is the compulsory deductible in the ICICI Lombard private car package policy?",
     ["icici_lombard_private_car_wording.pdf", "icici_lombard_bundled_private_car_wording.pdf",
      "icici_lombard_private_car_prospectus.pdf", "icici_lombard_private_car_cis.pdf"]),
    ("What is not covered under the ICICI Lombard goods carrying vehicle policy?",
     ["icici_lombard_goods_vehicle_wording.pdf"]),
    ("What is the free look period in HDFC Life Click 2 Protect Supreme Plus?",
     ["hdfc_life_c2p_supreme_plus_policy_bond.pdf", "hdfc_life_c2p_supreme_plus_cis.pdf"]),
    ("What is the minimum entry age for LIC Tech Term?",
     ["lic_tech_term_brochure.pdf"]),
    ("Within how many days must an insurer settle a claim as per the IRDAI master circular?",
     ["irdai_mc_protection_of_policyholders_2024.pdf"]),
]

show_answers = "--answers" in sys.argv
use_filter = "--no-filter" not in sys.argv
if show_answers:
    from policypilot.graph.answer_graph import ask

with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    file_of = {r["id"]: r["file_name"] for r in conn.execute("select id, file_name from documents").fetchall()}

    top1_ok = 0
    right_chunks = total_chunks = 0
    for number, (question, expected) in enumerate(TESTS, start=1):
        hits = [h for h in retrieve(conn, question, top_n=5, use_doc_filter=use_filter)
                if h.get("added_for") is None]                                           # the 5 search hits
        files = [file_of[h["document_id"]] for h in hits]
        good = sum(f in expected for f in files)
        top1 = bool(files) and files[0] in expected
        top1_ok += top1
        right_chunks += good
        total_chunks += len(files)

        print(f"\n[{number}] {'PASS' if top1 else 'FAIL'}  {good}/{len(files)} chunks from the right document")
        print(f"    Q: {question}")
        print(f"    expected : {', '.join(expected)}")
        if use_filter:
            found = detect_documents(conn, question)
            print(f"    filter   : {'none (all documents)' if not found else '; '.join(found['titles'])}")
            if found:
                print(f"    searched : {found['search_text']}")
        for i, (h, f) in enumerate(zip(hits, files), start=1):
            mark = "ok " if f in expected else "XX "
            print(f"    {mark}#{i} {f}  (chunk {h['chunk_index']}, page {h['page_start']})")

        if show_answers:
            result = ask(question)
            print(f"    ANSWER: {result['answer']}")
            for s in result["sources"]:
                print(f"       [{s['number']}] {s['document']} | page {s['page_start']}")

    print("\n" + "=" * 90)
    print("Document filter:", "ON" if use_filter else "OFF (--no-filter)")
    print(f"Top-1 from the right document : {top1_ok}/{len(TESTS)}")
    print(f"Chunks from the right document: {right_chunks}/{total_chunks} "
          f"({100 * right_chunks / max(total_chunks, 1):.0f}%)")