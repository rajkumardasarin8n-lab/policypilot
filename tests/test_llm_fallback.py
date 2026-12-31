"""Gemini -> Groq fallback (D55). Both providers are faked."""
import pytest

from policypilot.graph import llm


def test_gemini_answers_when_it_works(monkeypatch):
    monkeypatch.setattr(llm, "call_gemini", lambda s, p, model=llm.GEMINI_MODEL: "from gemini")
    assert llm.call_llm("sys", "q") == ("from gemini", f"gemini:{llm.GEMINI_MODEL}")


def test_groq_answers_when_gemini_fails(monkeypatch):
    def gemini_down(*args, **kwargs):
        raise RuntimeError("429 quota exceeded")
    monkeypatch.setattr(llm, "call_gemini", gemini_down)
    monkeypatch.setattr(llm, "call_groq", lambda s, p: "from groq")
    assert llm.call_llm("sys", "q") == ("from groq", f"groq:{llm.GROQ_MODEL}")


def test_clear_error_when_both_fail(monkeypatch):
    def down(*args, **kwargs):
        raise RuntimeError("down")
    monkeypatch.setattr(llm, "call_gemini", down)
    monkeypatch.setattr(llm, "call_groq", down)
    with pytest.raises(RuntimeError, match="Both LLMs failed"):
        llm.call_llm("sys", "q")