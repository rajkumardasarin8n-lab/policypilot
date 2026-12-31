"""Retrieval helpers that need no database: synonyms, RRF merge, question patterns."""
from policypilot.retrieval.doc_filter import COMPARISON
from policypilot.retrieval.retriever import NAMED_PART, expand_synonyms, rrf_merge


def test_short_form_adds_full_form():
    assert "pre existing disease" in expand_synonyms("What is the PED waiting period?")
    assert "insured declared value" in expand_synonyms("What is my IDV?")


def test_two_letter_short_forms_only_in_capitals():
    """'OD'/'TP' expand; everyday words 'od'/'pa' in a sentence must not."""
    assert "own damage" in expand_synonyms("Is OD covered without TP?")
    assert expand_synonyms("is the od smell a pa issue?") == "is the od smell a pa issue?"


def test_full_form_adds_short_form():
    assert expand_synonyms("pre-existing disease waiting period").endswith("ped")


def test_rrf_keeps_each_lists_top_results():
    """D50: keyword #1 must survive even if vector search does not find it (golden Q34/Q36)."""
    vector = [{"id": i, "chunk_index": i} for i in range(1, 11)]
    keyword = [{"id": 99, "chunk_index": 99}] + [{"id": i, "chunk_index": i} for i in range(5, 14)]
    merged = rrf_merge(vector, keyword, top_n=5, reserve=2)
    assert 99 in [h["id"] for h in merged]
    assert len(merged) == 5


def test_comparison_words():
    for q in ["Does Micro have the same UIN as the regular wording?", "What is the key difference between A and B?",
              "Is the v03 bond identical to the v04 CIS?", "Star vs HDFC waiting period"]:
        assert COMPARISON.search(q), q
    assert not COMPARISON.search("What is the cataract limit in ICICI Lombard Arogya Sanjeevani?")


def test_named_part_pattern():
    assert NAMED_PART.search("What PED waiting period is stated in the Customer Information Sheet?")
    assert NAMED_PART.search("What does the CIS say?")
    assert not NAMED_PART.search("What is the cataract limit?")