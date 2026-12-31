"""Rules that need the real document list (read-only database queries, no LLM)."""
import json

import pytest

from policypilot.retrieval.clarify import check_ambiguity
from policypilot.retrieval.doc_filter import detect_documents

pytestmark = pytest.mark.db


def test_product_without_insurer_asks_back(db):
    """D54: Arogya Sanjeevani is sold by 9 insurers -> ask which one."""
    result = check_ambiguity(db, "What is the cataract limit in Arogya Sanjeevani?")
    assert result and len(result["insurers"]) == 9


def test_insurer_named_does_not_ask_back(db):
    assert check_ambiguity(db, "What is the cataract limit in ICICI Lombard Arogya Sanjeevani?") is None


def test_every_clarify_button_leads_to_exactly_that_insurer(db):
    """D57: clicking a button re-asks '<question> (<insurer>)?'."""
    question = "What is the cataract limit in Arogya Sanjeevani?"
    for insurer in check_ambiguity(db, question)["insurers"]:
        found = detect_documents(db, f"{question.rstrip(' ?')} ({insurer})?")
        assert found and found["insurers"] == [insurer], insurer


@pytest.mark.parametrize("question, expected_files", [
    ("Does IFFCO-Tokio Arogya Sanjeevani Micro have the same UIN as the regular IFFCO-Tokio Arogya Sanjeevani wording?",
     {"iffco_tokio_arogya_sanjeevani.pdf", "iffco_tokio_arogya_sanjeevani_micro.pdf"}),
    ("What is the key difference between the ICICI Lombard Private Car Liability Only wording and the Stand-Alone Own Damage wording?",
     {"icici_lombard_private_car_liability_wording.pdf", "icici_lombard_standalone_od_wording.pdf"}),
])
def test_comparison_searches_both_documents(db, question, expected_files):
    """D65: a comparison keeps BOTH documents, not only the best-scoring one."""
    found = detect_documents(db, question)
    files = {r["file_name"] for r in db.execute("select file_name from documents where id = any(%s)",
                                                 (found["document_ids"],))}
    assert found["comparison"] and files == expected_files


def test_golden_questions_never_trigger_comparison(db):
    for q in json.load(open("data/eval/golden_set.json", encoding="utf-8")):
        found = detect_documents(db, q["question"])
        assert not (found and found["comparison"]), q["id"]


def test_every_policy_document_has_a_uin(db):
    """D65: all indexed documents except the IRDAI circular have a UIN after the backfill."""
    missing = [r["file_name"] for r in db.execute(
        "select file_name from documents where status = 'indexed' and uin is null")]
    assert missing == ["irdai_mc_protection_of_policyholders_2024.pdf"]