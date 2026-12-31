"""Batch 5 (D74): terminology-aware query expansion for retrieval (PP-040).

Problem: users and documents use different words. PP-040 asks for "durations" and "third-party liability";
the wording says "three years" and "Act Liability", so the right chunk ranked vector #10 / keyword #21.

Fix: keep the ORIGINAL search and ADD a second search with the question rewritten in policy-document language.
The two result lists are merged with RRF (top 2 of each kept), so the original path never loses its results.

Safety rules:
  * OFF unless QUERY_EXPANSION_ENABLED=true in .env (compare all 70 questions with it off and on first).
  * The rewrite may add synonyms and document terms only - never numbers, amounts, durations or facts
    (a rewrite containing a number that is not in the question is rejected).
  * Runs on Groq (separate free limit), not Gemini; cached in Redis for 7 days.
  * Any problem (Groq down, bad rewrite, no key) -> None -> the normal single search is used. Never an error.
"""
import os
import re

from policypilot import cache
from policypilot.logging_setup import get_logger, safe

log = get_logger("expand")

REWRITE_PROMPT = """You rewrite a user's insurance question into the vocabulary that insurance policy documents use,
so that a search engine can find the right clause. Rules:
- Output ONE line only, at most 40 words. No explanation, no quotes.
- Keep every subject of the question. Add synonyms and the terms policy wordings use
  (for example: period of insurance, period of cover, years, risk start date, sum insured, waiting period,
  exclusion, section, liability, own damage, personal accident, pre-existing disease, co-payment, endorsement).
- Do NOT answer the question. Do NOT add numbers, amounts, durations, dates or any fact that is not in the question.
- Do NOT add insurer or product names."""


def enabled() -> bool:
    return os.getenv("QUERY_EXPANSION_ENABLED", "false").lower() == "true"


def valid(question: str, rewrite: str) -> bool:
    """One line, sensible length, different from the question, and no NEW numbers."""
    if not rewrite or "\n" in rewrite.strip() or not 10 <= len(rewrite) <= 400:
        return False
    if rewrite.strip().lower() == question.strip().lower():
        return False
    return set(re.findall(r"\d+", rewrite)) <= set(re.findall(r"\d+", question))


def expand_query(question: str) -> str | None:
    """The rewritten question, or None (then only the original search runs)."""
    if not enabled():
        return None
    cached = cache.get_text("rewrite", question)
    if cached:
        return cached
    try:
        from policypilot.graph.llm import call_groq
        rewrite = call_groq(REWRITE_PROMPT, question).strip().strip('"')
    except Exception as error:
        log.warning("expand_skipped error=%s detail=%r", type(error).__name__, safe(error, 80))
        return None
    if not valid(question, rewrite):
        log.info("expand_rejected rewrite_chars=%d", len(rewrite or ""))   # never the text itself (privacy)
        return None
    cache.put_text("rewrite", question, rewrite, ttl=7 * 24 * 3600)
    return rewrite
