import time

from policypilot.graph.answer_graph import ask

questions = [
    "What is the waiting period for pre-existing diseases?",
    "Is cataract treatment covered in the first year?",
    "What is the grace period for monthly premium payment?",
    "What is the air ambulance limit?",
    "What is the premium for a 35 year old?",          # NOT in the policy wording: should say "couldn't find"
]

for q in questions:
    start = time.time()
    result = ask(q)
    seconds = time.time() - start

    print("=" * 100)
    print(f"QUESTION: {q}   ({seconds:.1f} s, {len(result['chunks'])} chunks given to the LLM)")
    print(f"\nANSWER:\n{result['answer']}")
    if result["sources"]:
        print("\nSOURCES:")
        for s in result["sources"]:
            pages = s["page_start"] if s["page_start"] == s["page_end"] else f"{s['page_start']}-{s['page_end']}"
            print(f"   [{s['number']}] {s['document']} | page {pages} | {s['section'][:50]} | chunk {s['chunk_index']}")
    print()
    