"""Step 2: questions that name a product but no insurer.

Problem: "What is the cataract limit in Arogya Sanjeevani?" matches 9 insurers' documents. Searching all of
them can mix one insurer's numbers with another's, which is a wrong answer in insurance.

Rule (no LLM: fast, free, testable):
  1. The question names an insurer      -> nothing to clarify (the normal document filter handles it).
  2. It names a product that 2+ insurers sell -> ask back: "Which insurer's policy do you mean?"
  3. It names a product only one insurer sells, or no product at all -> answer as before.

A product counts as named when the question contains 2+ of the title's product words
("arogya sanjeevani"), or all of them when the title has only one ("Care Supreme" -> "supreme").
"""
from policypilot.retrieval.doc_filter import GENERIC_WORDS, detect_documents, words

# Words in some titles that describe the file, not the product
EXTRA_IGNORED = {"scanned", "copy", "micro", "v", "22", "13", "2024"}


def product_words(title: str, insurer: str) -> set[str]:
    """Title words that name the product ("Arogya Sanjeevani Policy, Go Digit - Policy Wordings" -> {arogya, sanjeevani})."""
    return {w for w in words(title) - GENERIC_WORDS - EXTRA_IGNORED - words(insurer) if not w.isdigit()}


def names_product(question_words: set[str], title_words: set[str]) -> bool:
    found = len(question_words & title_words)
    return found >= 2 or (found >= 1 and found == len(title_words))


def check_ambiguity(conn, question: str) -> dict | None:
    """Returns None (go ahead and answer) or {"insurers": [...], "titles": [...], "message": "..."} (ask back)."""
    if detect_documents(conn, question):          # an insurer is named -> the existing filter takes over
        return None

    rows = conn.execute(
        "select d.title, i.name as insurer from documents d join insurers i on i.id = d.insurer_id "
        "where d.status = 'indexed'"
    ).fetchall()
    question_words = words(question)
    matches = [r for r in rows if names_product(question_words, product_words(r["title"], r["insurer"]))]
    insurers = sorted({r["insurer"] for r in matches})
    if len(insurers) < 2:
        return None

    example = f'"{question.rstrip("?")} in {insurers[0]}?"'
    message = (f"This product is offered by {len(insurers)} insurers, and their rules and limits can differ. "
               f"Which insurer's policy do you mean: {', '.join(insurers)}? "
               f"Please ask again with the insurer's name, for example {example}")
    return {"insurers": insurers, "titles": sorted(r["title"] for r in matches), "message": message}