"""Step 2 test: which questions get "Which insurer do you mean?" (no LLM, no search, just the rule).

Run:  .venv\\Scripts\\python.exe -m learn.clarify_test
Part A: new questions, each with the result we expect.
Part B: all golden-set questions must NOT be asked back (proves the old behaviour is unchanged).
"""
import json
import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from policypilot.retrieval.clarify import check_ambiguity

load_dotenv()

# (question, should we ask back?)
CASES = [
    ("What is the cataract limit in Arogya Sanjeevani?", True),          # 9 insurers sell it
    ("What is the waiting period for pre-existing diseases in arogya sanjeevani policy?", True),
    ("What is the cataract limit in ICICI Lombard Arogya Sanjeevani?", False),  # insurer named
    ("What is the cataract limit in Go Digit Arogya Sanjeevani?", False),
    ("What is the room rent limit in Star Comprehensive?", False),        # only Star sells it
    ("What does co-payment mean in health insurance?", False),            # no product: general question
    ("What is the grace period in Optima Secure?", False),                # only HDFC ERGO
    ("What is the free look period?", False),                             # no product
]

with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
    print("=== A. New questions ===")
    ok = 0
    for question, expected in CASES:
        result = check_ambiguity(conn, question)
        asked = result is not None
        ok += asked == expected
        print(f"{'OK  ' if asked == expected else 'XX  '} ask back={asked!s:5}  {question}")
        if result:
            print(f"      insurers ({len(result['insurers'])}): {', '.join(result['insurers'])}")
    print(f"A: {ok}/{len(CASES)} as expected\n")

    print("=== B. Golden set must be unchanged ===")
    gold = json.load(open("data/eval/golden_set.json", encoding="utf-8"))
    changed = [q["id"] for q in gold if check_ambiguity(conn, q["question"])]
    print(f"B: {len(gold) - len(changed)}/{len(gold)} unchanged" + (f"  CHANGED: {changed}" if changed else ""))

    print("\n=== Example reply ===")
    print(check_ambiguity(conn, CASES[0][0])["message"])