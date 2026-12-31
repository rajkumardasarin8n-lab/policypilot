"""Ask one golden-set question several times, to see whether an answer is stable.

    .venv\\Scripts\\python.exe -m learn.ask_repeat Q01 3
"""
import json
import sys
import time

from policypilot.graph.answer_graph import ask

qid = sys.argv[1] if len(sys.argv) > 1 else "Q01"
times = int(sys.argv[2]) if len(sys.argv) > 2 else 3
q = {g["id"]: g for g in json.load(open("data/eval/golden_set.json", encoding="utf-8"))}[qid]
print(f"{qid}: {q['question']}\nexpected: {q['answer']}\n")

for run in range(1, times + 1):
    result = ask(q["question"])
    print(f"--- run {run} ---")
    for n, c in enumerate(result["chunks"], start=1):
        print(f"   [{n}] {c['file_name']} p{c['page_start']} | {c['section_title'][:70]}")
    print(f"   ANSWER: {result['answer']}\n")
    time.sleep(2)