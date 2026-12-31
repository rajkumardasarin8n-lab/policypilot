"""D82: the final-evaluation scoring rules, the judge flow (with a FAKE judge - no AI calls) and the API option."""
import asyncio
import math

import pytest
from fastapi.testclient import TestClient

import evaluation.final_eval as fe
import policypilot.api.main as api

EXPECTED = {"star_wording.pdf": [7, 8]}


def chunk(file, start, end=None, text="some text"):
    return {"file_name": file, "page_start": start, "page_end": end or start, "text": text}


# ---------- rules ----------
def test_match_score_page_file_or_nothing():
    assert fe.match_score([chunk("star_wording.pdf", 8)], EXPECTED) == 2
    assert fe.match_score([chunk("star_wording.pdf", 30)], EXPECTED) == 1
    assert fe.match_score([chunk("other.pdf", 8)], EXPECTED) == 0
    assert fe.match_score([chunk("other.pdf", 8)], {}) is None           # nothing expected (out of corpus)


def test_page_precision_rewards_useful_chunks_at_the_top():
    top = [chunk("star_wording.pdf", 7), chunk("other.pdf", 1), chunk("other.pdf", 2)]
    bottom = [chunk("other.pdf", 1), chunk("other.pdf", 2), chunk("star_wording.pdf", 7)]
    assert fe.page_precision(top, EXPECTED) == 1.0
    assert fe.page_precision(bottom, EXPECTED) == pytest.approx(0.333, abs=0.001)


def test_page_recall_counts_expected_pages_found():
    assert fe.page_recall([chunk("star_wording.pdf", 7, 8)], EXPECTED) == 1.0
    assert fe.page_recall([chunk("star_wording.pdf", 7)], EXPECTED) == 0.5


def test_isolation_catches_other_insurers():
    assert fe.isolation([chunk("star_wording.pdf", 7)], EXPECTED, answered=True) == 2
    assert fe.isolation([chunk("star_wording.pdf", 7), chunk("hdfc.pdf", 3)], EXPECTED, answered=True) == 1
    assert fe.isolation([chunk("hdfc.pdf", 3)], EXPECTED, answered=True) == 0
    assert fe.isolation([], EXPECTED, answered=False) == 2                # a refusal mixes nothing


def test_judge_sees_the_same_header_as_the_answering_llm():
    """D83: the UIN is in PolicyPilot's source header, not in the chunk text - RAGAS must see the header too."""
    retrieved = [{"number": 1, "document": "Arogya Sanjeevani - Aditya Birla", "uin": "ADIHLIP20170V011920",
                  "file_name": "a.pdf", "page_start": 5, "page_end": 5, "section": "II.a Cumulative Bonus",
                  "text": "Cumulative Bonus will be increased by 5%"},
                 {"number": 2, "file_name": "a.pdf", "page_start": 6, "page_end": 7, "text": None}]
    contexts = fe.judge_contexts(retrieved)
    assert contexts == ["[1] Arogya Sanjeevani - Aditya Birla (UIN ADIHLIP20170V011920) | page 5 | II.a Cumulative Bonus\n"
                        "Cumulative Bonus will be increased by 5%"]


def test_faithfulness_scale():
    assert [fe.to_scale(v) for v in (0.95, 0.6, 0.2, None, math.nan)] == [2, 1, 0, None, None]


def item(**extra):
    base = {"id": "PP-X", "type": "Positive – direct retrieval", "question": "Waiting period?", "reference": "36 months",
            "behaviour": "", "negative": False, "expected": EXPECTED, "status": "answered",
            "answer": "36 months of continuous coverage [1].", "sources": [chunk("star_wording.pdf", 7)],
            "retrieved": [chunk("star_wording.pdf", 7)]}
    base.update(extra)
    return base


def test_rules_for_positive_refusal_and_negative_tests():
    assert fe.rule_scores(item())["citation"] == 2
    refused = fe.rule_scores(item(status="not_found", answer="I couldn't find this in the policy documents.",
                                  sources=[]))
    assert refused["completeness"] == 0 and refused["answered"] is False          # positive must be answered
    negative = fe.rule_scores(item(type="Negative – out of corpus", negative=True, expected={},
                                   status="out_of_scope", sources=[], retrieved=[]))
    assert negative["abstention"] == 2 and negative["retrieval"] is None and negative["isolation"] == 2


# ---------- the judge flow, with fakes ----------
class FakeJudge:
    def __init__(self):
        self.prompts = []

    async def agenerate(self, prompt, model):
        self.prompts.append(prompt)
        return model(score=1, reason="misses the buy-back condition")


class FakeMetric:
    def __init__(self, value):
        self.value = value

    def __call__(self, **kwargs):
        return self

    async def ascore(self, **kwargs):
        if self.value == "boom":
            raise TimeoutError("judge timeout")
        return type("R", (), {"value": self.value})()


def test_judge_scores_positive_answer(monkeypatch):
    collections = pytest.importorskip("ragas.metrics.collections")
    monkeypatch.setattr(collections, "Faithfulness", FakeMetric(0.92))
    monkeypatch.setattr(collections, "AnswerRelevancy", FakeMetric(0.81))
    judge = FakeJudge()
    ai = asyncio.run(fe.judge_scores({**item(), **fe.rule_scores(item())}, judge, embeddings=None))
    assert ai["ragas_faithfulness"] == 0.92 and ai["ragas_answer_relevancy"] == 0.81
    assert ai["completeness"] == 1 and "36 months" in judge.prompts[0]                # expected answer in the prompt
    record = fe.score_record({**item(), "rules": fe.rule_scores(item())}, ai, "fake")
    assert record["faithfulness"] == 2


def test_one_failing_metric_does_not_lose_the_others(monkeypatch):
    collections = pytest.importorskip("ragas.metrics.collections")
    monkeypatch.setattr(collections, "Faithfulness", FakeMetric("boom"))
    monkeypatch.setattr(collections, "AnswerRelevancy", FakeMetric(0.7))
    ai = asyncio.run(fe.judge_scores({**item(), **fe.rule_scores(item())}, FakeJudge(), embeddings=None))
    assert ai["ragas_answer_relevancy"] == 0.7 and ai["completeness"] == 1
    assert ai["errors"] and "faithfulness" in ai["errors"][0]


def test_negative_test_answered_goes_to_the_abstention_judge(monkeypatch):
    collections = pytest.importorskip("ragas.metrics.collections")
    monkeypatch.setattr(collections, "Faithfulness", FakeMetric(0.5))
    judge = FakeJudge()
    neg = item(type="Negative – cross-insurer trap", negative=True, behaviour="Must not use HDFC rules")
    ai = asyncio.run(fe.judge_scores({**neg, **fe.rule_scores(neg)}, judge, embeddings=None))
    assert ai["abstention"] == 1 and "NEGATIVE (trap) test" in judge.prompts[0] and "completeness" not in ai


# ---------- the report ----------
def test_report_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(fe, "OUT", tmp_path)
    monkeypatch.setattr(fe, "ANSWERS", tmp_path / "answers.jsonl")
    monkeypatch.setattr(fe, "SCORES", tmp_path / "scores.jsonl")
    fe.append_jsonl(fe.ANSWERS, item(trace_id="t1", time_ms=900))
    fe.append_jsonl(fe.SCORES, {"id": "PP-X", "judge": "fake", "retrieval": 2, "faithfulness": 2, "completeness": 1,
                                "citation": 2, "abstention": None, "isolation": 2, "ragas_faithfulness": 0.92})
    fe.write_report([item()])
    assert len(list(tmp_path.glob("final_eval_*.xlsx"))) == 1
    summary = fe.summary_rows([{**item(), "completeness": 1, "retrieval": 2}])
    assert summary[0][0] == "All" and summary[0][4] == "1.00 / 2  (50%)"   # completeness 1 of 2


# ---------- API option ----------
class Graph:
    def invoke(self, state):
        return {"clarify": None, "answer": "36 months [1]", "llm": "gemini:fake", "sources": [],
                "chunks": [{"doc_title": "Star", "file_name": "star.pdf", "page_start": 7, "page_end": 7,
                            "section_title": "Exclusions", "content": "excluded until 36 months"}]}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "build_graph", lambda: Graph())
    monkeypatch.setattr(api, "get_model", lambda: None)
    with TestClient(api.app) as c:
        yield c


def test_chunk_text_only_when_asked(client):
    normal = client.post("/ask", json={"question": "waiting period?", "use_cache": False}).json()
    assert normal["retrieved"][0]["text"] is None                            # the UI never gets chunk text
    evaluation = client.post("/ask", json={"question": "waiting period?", "use_cache": False,
                                           "include_context": True}).json()
    assert evaluation["retrieved"][0]["text"] == "excluded until 36 months"


# ---------- D85: what the judge sees + human review ----------
NOTE = ("Note: 2 versions of this product are in the library: A (UIN 101N189V03); B (UIN 101N189V04). "
        "Each fact below names its version - choose one version to see answers from that version only.\n\n")


def test_version_note_added_by_our_code_is_not_judged():
    assert fe.judged_answer(NOTE + "The CIS leaves the Sum Assured blank [5].") == "The CIS leaves the Sum Assured blank [5]."


def test_absence_statements_are_left_out_of_faithfulness_only():
    answer = ("Your individual IDV is shown in your individual Policy Schedule and not in these documents [1]. "
              "The IDV is based on the manufacturer's listed selling price [1].")
    assert fe.factual_part(answer) == "The IDV is based on the manufacturer's listed selling price [1]."
    assert fe.factual_part("I couldn't find this in the policy documents.") == ""      # nothing left -> not scored


def test_human_review_changes_the_after_review_numbers_only(tmp_path, monkeypatch):
    monkeypatch.setattr(fe, "OUT", tmp_path)
    monkeypatch.setattr(fe, "ANSWERS", tmp_path / "answers.jsonl")
    monkeypatch.setattr(fe, "SCORES", tmp_path / "scores.jsonl")
    monkeypatch.setattr(fe, "REVIEW", tmp_path / "review.csv")
    fe.append_jsonl(fe.ANSWERS, item())
    fe.append_jsonl(fe.SCORES, {"id": "PP-X", "judge": "fake", "faithfulness": 0, "completeness": 2})
    (tmp_path / "review.csv").write_text('id,dimension,score,note\nPP-X,faithfulness,2,"judge failure"\n'
                                         'PP-X,unknown_dim,1,ignored\n', encoding="utf-8")
    reviews = fe.load_reviews()
    assert reviews == {"PP-X": {"faithfulness": (2, "judge failure")}}
    records = [{**item(), "faithfulness": 0}]
    assert fe.apply_reviews(records, reviews)[0]["faithfulness"] == 2 and records[0]["faithfulness"] == 0
    fe.write_report([item()])
    import openpyxl
    wb = openpyxl.load_workbook(next(tmp_path.glob("final_eval_*.xlsx")))
    assert "Human review" in wb.sheetnames
    labels = [row[0] for row in wb["Summary"].iter_rows(values_only=True) if row[0]]
    assert "Automatic - All" in labels and "After human review - All" in labels   # both are always reported
