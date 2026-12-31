"""The answer step (generate_node): refusals, citations, versions. The LLM is faked."""
from policypilot.graph.answer_graph import NOT_FOUND, SYSTEM_PROMPT, generate_node, is_refusal
from tests.conftest import make_chunk

CHUNKS = [make_chunk(n) for n in range(1, 6)]


def test_normal_answer_keeps_only_cited_sources(fake_llm):
    fake_llm("The limit is 25% or Rs 40,000 per eye [1, 3].")
    result = generate_node({"question": "q", "chunks": CHUNKS})
    assert [s["number"] for s in result["sources"]] == [1, 3]       # only what the answer cited
    assert result["llm"] == "gemini:fake"


def test_refusal_with_citations_is_cleaned(fake_llm):
    """D62: the model sometimes cites sources in a refusal -> exact refusal, no sources."""
    fake_llm("I couldn't find this in the policy documents [1, 2, 3].")
    result = generate_node({"question": "q", "chunks": CHUNKS})
    assert result["answer"] == NOT_FOUND
    assert result["sources"] == []


def test_refusal_with_curly_apostrophe_is_cleaned(fake_llm):
    fake_llm("I couldn\u2019t find this in the policy documents.")
    assert generate_node({"question": "q", "chunks": CHUNKS})["sources"] == []


def test_groq_citation_format_is_read(fake_llm):
    """D67: gpt-oss writes 【1】 or 【3†L5-L9】 instead of [1]."""
    fake_llm("Rs 500 per day【1】 and ₹2,000 for EVs【3†L5-L9】.", model="groq:fake")
    result = generate_node({"question": "q", "chunks": CHUNKS})
    assert [s["number"] for s in result["sources"]] == [1, 3]
    assert "【" not in result["answer"]


def test_sources_show_uin_and_product_code_to_the_model(fake_llm):
    """D65: the model must see each document's version (UIN) to keep versions apart."""
    calls = fake_llm("90 days [1].")
    chunk = make_chunk(1, uin="101N189V03", product_code="3003")
    result = generate_node({"question": "q", "chunks": [chunk]})
    assert "(UIN 101N189V03, product code 3003)" in calls["prompt"]
    assert result["sources"][0]["uin"] == "101N189V03"


def test_is_refusal_only_for_one_sentence_refusals():
    assert is_refusal("The documents do not say [1, 2].")
    assert is_refusal("These documents do not contain information about your claim [3].")
    # a partial answer that also gives facts is kept as an answer
    assert not is_refusal("The documents do not contain the regular wording. The Micro UIN is X [1].")
    assert not is_refusal("No, the policy is commercial [3].")


def test_prompt_keeps_the_key_rules():
    """If someone edits the prompt and drops a rule, this fails."""
    for rule in ["Use ONLY the numbered sources", "Policy Schedule", "placeholder", "unconditional",
                 "different UINs", "Customer Information Sheet", "comparing two documents"]:
        assert rule in SYSTEM_PROMPT, rule