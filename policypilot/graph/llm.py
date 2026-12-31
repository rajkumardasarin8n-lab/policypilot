"""Step 3: one function to call an LLM, with a fallback.

Gemini is the main model. If the Gemini call fails (free-tier limit reached = error 429, server down,
timeout, wrong key), the same prompt goes to Groq, so the user still gets an answer.
Both run at temperature 0 and get the SAME system prompt and sources, so the rules (only sources,
cite [n], "I couldn't find this...") stay identical.
"""
import contextvars
import os

from dotenv import load_dotenv

from policypilot import tracing
from policypilot.logging_setup import get_logger, safe
from google import genai
from google.genai import types

load_dotenv()
log = get_logger("llm")

GEMINI_MODEL = "gemini-3.5-flash-lite"
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")   # change in .env if Groq retires it
# (llama-3.3-70b-versatile was the first choice but is no longer offered to free keys, Dec 2026)
TIMEOUT_SECONDS = 30

# Token counts of the last LLM call in THIS request (for Langfuse, D81). Per request, like the trace id.
_last_usage = contextvars.ContextVar("last_usage", default=None)


def _tokens(input_tokens, output_tokens) -> dict | None:
    if input_tokens is None and output_tokens is None:
        return None
    return {"input": int(input_tokens or 0), "output": int(output_tokens or 0)}


def call_gemini(system: str, prompt: str, model: str = GEMINI_MODEL) -> str:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"],
                          http_options=types.HttpOptions(timeout=TIMEOUT_SECONDS * 1000))   # milliseconds
    response = client.models.generate_content(
        model=model, contents=prompt,
        config=types.GenerateContentConfig(system_instruction=system, temperature=0),
    )
    usage = getattr(response, "usage_metadata", None)
    _last_usage.set(_tokens(getattr(usage, "prompt_token_count", None), getattr(usage, "candidates_token_count", None)))
    return response.text or ""          # empty if Gemini blocked the reply


def call_groq(system: str, prompt: str) -> str:
    from groq import Groq               # imported here: the app still starts if groq is not installed
    client = Groq(api_key=os.environ["GROQ_API_KEY"], timeout=TIMEOUT_SECONDS)
    response = client.chat.completions.create(
        model=GROQ_MODEL, temperature=0,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    )
    usage = getattr(response, "usage", None)
    _last_usage.set(_tokens(getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None)))
    return response.choices[0].message.content or ""


def call_llm(system: str, prompt: str, gemini_model: str = GEMINI_MODEL) -> tuple[str, str]:
    """Returns (answer text, which model answered). Raises only if BOTH providers fail."""
    _last_usage.set(None)
    try:
        text = call_gemini(system, prompt, gemini_model)
        tracing.record_llm(f"gemini:{gemini_model}", _last_usage.get(), system, prompt, text)
        return text, f"gemini:{gemini_model}"
    except Exception as gemini_error:                          # any Gemini failure -> try Groq
        log.warning("gemini_failed error=%s detail=%r -> using Groq", type(gemini_error).__name__,
                    safe(gemini_error))
        try:
            text = call_groq(system, prompt)
            tracing.record_llm(f"groq:{GROQ_MODEL}", _last_usage.get(), system, prompt, text,
                               fallback_reason=type(gemini_error).__name__)
            return text, f"groq:{GROQ_MODEL}"
        except Exception as groq_error:
            log.error("groq_failed error=%s detail=%r -> no LLM available", type(groq_error).__name__,
                      safe(groq_error))
            raise RuntimeError(f"Both LLMs failed. Gemini: {gemini_error} | Groq: {groq_error}") from groq_error
