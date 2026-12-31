"""Batch 5 (D74): query expansion (PP-040), UIN filter and version note (PP-070 / PP-059). No real LLM."""
import pytest

import policypilot.retrieval.retriever as retriever
from policypilot import cache
from policypilot.graph.answer_graph import generate_node, version_options
from policypilot.retrieval import query_expansion
from tests.conftest import make_chunk

QUESTION = "In the wording, what durations are stated for third-party liability, personal accident and own-damage sections?"
REWRITE = "how many years each section is covered: Section I liability, Section III personal accident, Section IV own damage"


# ---------- query expansion ----------
def test_rewrite_validation():
    assert query_expansion.valid(QUESTION, REWRITE)
    assert not query_expansion.valid(QUESTION, "Section I is covered for 3 years")      # adds a number = a fact
    assert not query_expansion.valid(QUESTION, "line one\nline two")
    assert not query_expansion.valid(QUESTION, QUESTION)


def test_expansion_off_by_default(monkeypatch):
    monkeypatch.delenv("QUERY_EXPANSION_ENABLED", raising=False)
    assert query_expansion.expand_query(QUESTION) is None


def test_expansion_on_uses_groq_and_caches(monkeypatch):
    from policypilot.graph import llm
    store = {}
    monkeypatch.setenv("QUERY_EXPANSION_ENABLED", "true")
    monkeypatch.setattr(llm, "call_groq", lambda system, prompt: REWRITE)
    monkeypatch.setattr(cache, "get_text", lambda kind, text: store.get(text))
    monkeypatch.setattr(cache, "put_text", lambda kind, text, value, ttl=0: store.__setitem__(text, value))
    assert query_expansion.expand_query(QUESTION) == REWRITE
    monkeypatch.setattr(llm, "call_groq", lambda s, p: (_ for _ in ()).throw(AssertionError("not cached")))
    assert query_expansion.expand_query(QUESTION) == REWRITE                              # 2nd time from cache


def test_expansion_problem_falls_back_to_none(monkeypatch):
    from policypilot.graph import llm
    monkeypatch.setenv("QUERY_EXPANSION_ENABLED", "true")
    def groq_down(*a, **k):
        raise RuntimeError("groq down")
    monkeypatch.setattr(llm, "call_groq", groq_down)
    assert query_expansion.expand_query(QUESTION) is None
    monkeypatch.setattr(llm, "call_groq", lambda s, p: "Section I: 3 years")              # invalid -> rejected
    assert query_expansion.expand_query(QUESTION) is None


def test_dual_search_keeps_original_and_adds_the_rewrite_hit(monkeypatch):
    """PP-040: the chunk only the rewritten search finds must reach the final top 5."""
    original = [{"id": i, "chunk_index": i, "document_id": "d"} for i in range(10, 15)]
    rewritten = [{"id": 99, "chunk_index": 1, "document_id": "d"}] + original[:4]
    monkeypatch.setattr(retriever, "hybrid_search",
                        lambda conn, text, **kw: rewritten if text == REWRITE else original)
    monkeypatch.setattr(query_expansion, "expand_query", lambda q: REWRITE)
    hits = retriever.retrieve(None, QUESTION, use_doc_filter=False, use_neighbours=False, use_expansion=True)
    ids = [h["id"] for h in hits]
    assert 99 in ids and 10 in ids and len(hits) == 5


def test_no_expansion_means_old_path(monkeypatch):
    original = [{"id": i, "chunk_index": i, "document_id": "d"} for i in range(10, 15)]
    monkeypatch.setattr(retriever, "hybrid_search", lambda conn, text, **kw: original)
    hits = retriever.retrieve(None, QUESTION, use_doc_filter=False, use_neighbours=False, use_expansion=False)
    assert [h["id"] for h in hits] == [10, 11, 12, 13, 14]


# ---------- versions ----------
BOND = make_chunk(1, doc_title="C2P Supreme Plus - Policy Bond", uin="101N189V03")
CIS = make_chunk(2, doc_title="C2P Supreme Plus - CIS", uin="101N189V04")


def test_two_versions_of_one_product_are_detected():
    assert version_options([BOND, CIS]) == ["C2P Supreme Plus - Policy Bond (UIN 101N189V03)",
                                            "C2P Supreme Plus - CIS (UIN 101N189V04)"]


def test_same_uin_or_different_products_are_not_versions():
    star_a = make_chunk(1, doc_title="Star wording", uin="SHAHLIP25037V082425")
    star_b = make_chunk(2, doc_title="Star prospectus", uin="SHAHLIP25037V082425")
    other = make_chunk(3, doc_title="LIC", uin="512N333V01")
    assert version_options([star_a, star_b]) == []
    assert version_options([BOND, other]) == []


def test_answer_names_the_versions_and_offers_a_choice(fake_llm):
    fake_llm("Bond v03: 90 days [1]. CIS v04: 90 days [2].")
    result = generate_node({"question": "What is the waiting period?", "chunks": [BOND, CIS]})
    assert result["answer"].startswith("Note: 2 versions of this product")
    assert len(result["version_options"]) == 2


def test_comparison_question_gets_no_version_note(fake_llm):
    fake_llm("No, different versions [1, 2].")
    result = generate_node({"question": "Is the v03 bond identical to the v04 CIS?", "chunks": [BOND, CIS]})
    assert not result["answer"].startswith("Note:") and result["version_options"] == []


def test_version_note_can_be_switched_off(fake_llm, monkeypatch):
    monkeypatch.setenv("VERSION_NOTE_ENABLED", "false")
    fake_llm("90 days [1].")
    assert generate_node({"question": "q", "chunks": [BOND, CIS]})["version_options"] == []


@pytest.mark.db
def test_typed_uin_searches_only_that_document(db, monkeypatch):
    seen = {}
    def fake_hybrid(conn, text, **kw):
        seen["ids"], seen["text"] = kw.get("document_ids"), text
        return []
    monkeypatch.setattr(retriever, "hybrid_search", fake_hybrid)
    retriever.retrieve(db, "What is the waiting period? (UIN 101N189V03)", use_neighbours=False, use_expansion=False)
    files = [r["file_name"] for r in db.execute("select file_name from documents where id = any(%s)", (seen["ids"],))]
    assert files == ["hdfc_life_c2p_supreme_plus_policy_bond.pdf"] and "101N189V03" not in seen["text"]


@pytest.mark.db
def test_unknown_uin_gives_no_sources(db):
    assert retriever.retrieve(db, "What is the waiting period? (UIN 999N999V99)", use_expansion=False) == []