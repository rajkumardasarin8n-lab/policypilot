"""Find which documents a question is about, from the insurer and product names it mentions.

Rules, not an LLM: fast, free, and every decision can be explained and tested.
  1. Insurer: look for the insurer's name or a known short name ("ICICI", "Go Digit", "LIC") in the question.
  2. Product: among that insurer's documents, keep those whose title shares the most product words with
     the question ("goods carrying vehicle", "supreme plus", "arogya sanjeevani").
  3. No insurer mentioned -> no filter (search all documents).
"""
import re

# Names people use for each insurer (lowercase). The key must equal insurers.name in the database.
# Words that are also everyday words are NOT used alone: "care" (day care), "national", "general".
INSURER_ALIASES = {
    "Star Health": ["star health", "star"],
    "Care Health": ["care health", "care supreme", "care insurance"],
    "HDFC ERGO": ["hdfc ergo", "ergo", "hdfc"],
    "HDFC Life": ["hdfc life", "click 2 protect", "click2protect", "hdfc"],
    "ICICI Lombard": ["icici lombard", "icici"],
    "Go Digit": ["go digit", "digit"],
    "IFFCO-Tokio": ["iffco tokio", "iffco-tokio", "iffco"],
    "National Insurance": ["national insurance", "nicl"],
    "New India Assurance": ["new india"],
    "Aditya Birla Health": ["aditya birla", "abhi"],
    "Universal Sompo": ["universal sompo", "sompo"],
    "SBI General": ["sbi general", "sbi"],
    "Liberty General": ["liberty general", "liberty"],
    "LIC": ["lic", "life insurance corporation"],
    "IRDAI": ["irdai", "irda", "master circular", "regulator"],
}

# Words in titles that say WHAT KIND of document it is, not which product -> ignored when matching products
GENERIC_WORDS = {
    "policy", "policies", "wording", "wordings", "insurance", "prospectus", "brochure", "terms", "and",
    "conditions", "customer", "information", "sheet", "bond", "cis", "with", "the", "of", "version", "my",
}


# Words that mean the question compares documents (D65)
COMPARISON = re.compile(r"\b(same|identical|similar|differ\w*|compar\w*|versus|vs\.?|both|between)\b", re.IGNORECASE)


def words(text: str) -> set[str]:
    """Lowercase words of 2+ characters ("Click 2 Protect" -> {"click", "protect"})."""
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1}


def mentions(question: str, alias: str) -> bool:
    """Whole-word match: "lic" matches "LIC's Tech Term" but not "licence"."""
    return re.search(rf"\b{re.escape(alias)}\b", question.lower()) is not None


def detect_documents(conn, question: str) -> dict | None:
    """Returns {"insurers": [...], "document_ids": [...], "titles": [...]} or None (= search everything)."""
    rows = conn.execute(
        "select d.id, d.title, i.name as insurer from documents d join insurers i on i.id = d.insurer_id "
        "where d.status = 'indexed'"
    ).fetchall()

    # 1. Which insurer(s) does the question mention?
    #    A short name shared by two insurers ("hdfc" = HDFC ERGO and HDFC Life) counts only when no
    #    specific name ("hdfc ergo", "click 2 protect") is in the question.
    all_aliases = [a for names in INSURER_ALIASES.values() for a in names]
    shared = {a for a in all_aliases if all_aliases.count(a) > 1}
    strong, weak = set(), set()
    for name in {r["insurer"] for r in rows}:
        for alias in INSURER_ALIASES.get(name, [name.lower()]):
            if mentions(question, alias):
                (weak if alias in shared else strong).add(name)
    insurers = sorted(strong or weak)
    if not insurers:
        return None

    # 2. For EACH insurer, keep its documents whose title shares the most product words with the question
    #    (no product word matched -> keep all of that insurer's documents)
    #    Score = (share of the title's product words found in the question, number found).
    #    The SHARE comes first: "bundled private car" matches 3/3 of "Bundled - Private Car Policy" (100%)
    #    but 4/6 of "Stand-alone Own Damage Private Car" (67%), even though "own damage" is in the question.
    #    The COUNT breaks ties: "Click 2 Protect Supreme Plus" (4 words) beats "Click 2 Protect Supreme" (3).
    question_words = words(question)
    comparison = COMPARISON.search(question) is not None
    chosen = []
    for insurer in insurers:
        candidates = []
        for r in rows:
            if r["insurer"] == insurer:
                product_words = {w for w in words(r["title"]) - GENERIC_WORDS - words(insurer) if not w.isdigit()}
                found = len(product_words & question_words)
                share = found / len(product_words) if product_words else 0
                candidates.append(((share, found), r))
        best = max(score for score, _ in candidates)
        # Comparison question ("same UIN as", "difference between A and B"): keep EVERY document whose product
        # words are all in the question, not only the single best one - both sides must be searched.
        # Of those, keep the ones matching the most words (the 2 best, more only on a tie), so a document whose
        # product words are just a subset ("Click 2 Protect Supreme" inside "... Supreme Plus") is left out.
        complete = sorted(((score[1], r) for score, r in candidates if score[0] == 1.0), key=lambda x: -x[0])
        if comparison and len(complete) >= 2:
            chosen += [r for count, r in complete if count >= complete[1][0]]
        else:
            chosen += [r for score, r in candidates if score == best]

    return {"insurers": insurers,
            "comparison": comparison and len(chosen) > 1,      # -> retrieve searches each document separately
            "document_ids": [r["id"] for r in chosen],
            "titles": [r["title"] for r in chosen],
            "search_text": strip_names(question, insurers, chosen)}


def strip_names(question: str, insurers: list[str], chosen: list[dict]) -> str:
    """Remove the insurer and product names from the question once the filter has used them.
    Inside the chosen documents every chunk is about that insurer/product, so these words add nothing;
    they only pull the cover page (which contains them all) to the top.
    "What is the cataract limit in ICICI Lombard Arogya Sanjeevani policy?" -> "What is the cataract limit in policy?" """
    text = question
    aliases = sorted({a for i in insurers for a in INSURER_ALIASES.get(i, [i.lower()])}, key=len, reverse=True)
    for alias in aliases:                                             # longest first: "icici lombard" before "icici"
        text = re.sub(rf"\b{re.escape(alias)}\b", " ", text, flags=re.IGNORECASE)
    product = set().union(*(words(r["title"]) - GENERIC_WORDS for r in chosen))
    for word in product:
        text = re.sub(rf"\b{re.escape(word)}\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+-\s+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([?.,])", r"\1", text)
    # safety: if no meaningful word is left ("Tell me about ICICI Arogya Sanjeevani"), search with the full question
    return text if words(text) - QUESTION_WORDS else question


# Words that carry no topic on their own (used only for the safety check above)
QUESTION_WORDS = {
    "what", "which", "who", "when", "where", "why", "how", "is", "are", "was", "the", "in", "of", "for", "to", "on",
    "does", "do", "did", "can", "under", "policy", "tell", "me", "about", "many", "much", "as", "per", "my", "this",
    "an", "and", "or", "it", "its", "any", "there", "please", "explain", "give", "details", "with",
}