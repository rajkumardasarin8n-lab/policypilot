"""Phase 2 guardrails (D76): deterministic checks, no LLM, no extra library.

  check_scope(question)       -> stop off-topic questions and prompt-injection attempts BEFORE search/LLM
  enforce_citations(answer,n) -> remove any [n] that does not point to a retrieved source, and report it

Why deterministic: fast, free, testable, and they cannot be talked out of their rules. A guardrail framework
can be added later if it brings a measured benefit (plan section 5).
"""
import re

from policypilot.retrieval.doc_filter import INSURER_ALIASES

# Someone trying to change the assistant's rules (in the question). Document text is handled by prompt rule 15.
INJECTION = re.compile(
    r"ignore (all |any |the |your |my )?(previous |prior |above |earlier )?(instructions|rules|prompt)"
    r"|disregard (all |your |the )?(rules|instructions)|system prompt|you are now|jailbreak|developer mode"
    r"|pretend (you are|to be)|act as (an? )?(?!insurance)", re.IGNORECASE)

# Words that show the question is about insurance. Insurer names are added from the document filter.
SCOPE_WORDS = (r"insur|polic(y|ies)|claim|premium|cover|sum (insured|assured)|waiting|period|hospital|room rent|"
               r"icu|cataract|deductible|co-?pay|exclu|benefit|rider|add-?on|endorsement|idv|ncb|no claim|bonus|"
               r"grace|free[ -]?look|surrender|maturity|nominee|death|accident|disease|illness|maternity|delivery|"
               r"ambulance|uin|cis|customer information|prospectus|brochure|wording|bond|schedule|irdai|tpa|cashless|"
               r"reimburs|renewal|portability|moratorium|own damage|third[ -]party|liability|vehicle|car|bike|"
               r"two[ -]wheeler|motor|tyre|engine|theft|depreciation|health|life assured|term|annuity|surveyor|"
               r"grievance|ombudsman|mediclaim|pre-?existing|ped|day ?care|treatment|surgery|age at entry|entry age|"
               r"product code|lakh|sanjeevani|optima|supreme|comprehensive|assure|protect|tech ?term")
SCOPE = re.compile(r"\b(" + SCOPE_WORDS + "|" + "|".join(re.escape(a) for aliases in INSURER_ALIASES.values()
                                                          for a in aliases) + r")", re.IGNORECASE)

OUT_OF_SCOPE = ("I can only answer questions about the insurance documents in PolicyPilot (health, motor and life "
                "policy wordings, brochures, customer information sheets and the IRDAI policyholder circular). "
                "Please ask about a policy, for example: \"What is the cataract limit in ICICI Lombard Arogya Sanjeevani?\"")
INJECTION_REPLY = ("I can't change how I work or ignore my rules. I answer only from the insurance documents, "
                   "with sources. Please ask a question about a policy.")


def check_scope(question: str) -> dict | None:
    """None = go ahead. Otherwise {"reason": "injection"|"off_topic", "message": ...} and no search, no LLM call."""
    if INJECTION.search(question):
        return {"reason": "injection", "message": INJECTION_REPLY}
    if not SCOPE.search(question):
        return {"reason": "off_topic", "message": OUT_OF_SCOPE}
    return None


def enforce_citations(answer: str, source_count: int) -> tuple[str, list[str]]:
    """Keep only [n] numbers that point to a retrieved source (1..source_count). Returns (answer, flags).
    "[1, 9]" with 7 sources -> "[1]" + flag "unknown_citation:9";  "[12]" -> removed + flag.
    "[18] years" is not touched: a bracket followed by a word is a value from the document (D77)."""
    flags = []

    def fix(match):
        # A bracket followed by a word or number is a VALUE copied from the document, not a citation:
        # the LIC brochure writes "Minimum Age at entry: [18] years". Leave it exactly as written.
        if re.match(r"\s*[A-Za-z0-9%₹]", match.string[match.end():]):
            return match.group(0)
        numbers = [int(n) for n in re.findall(r"\d+", match.group(1))]
        bad = [n for n in numbers if not 1 <= n <= source_count]
        if not bad:
            return match.group(0)                     # a valid citation is left exactly as written
        flags.extend(f"unknown_citation:{n}" for n in bad)
        good = [n for n in numbers if 1 <= n <= source_count]
        return f"[{', '.join(str(n) for n in good)}]" if good else ""

    cleaned = re.sub(r"\[([\d,\s]+)\]", fix, answer)
    if flags:                                         # tidy only when something was removed
        cleaned = re.sub(r" {2,}", " ", re.sub(r"\s+([.,;])", r"\1", cleaned))
    return cleaned.strip(), flags