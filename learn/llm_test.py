"""Step 3 test: Gemini -> Groq fallback.

Run:  .venv\\Scripts\\python.exe -m learn.llm_test
  1. Lists the Groq chat models your key can use (checks GROQ_MODEL is one of them).
  2. Calls Groq directly.
  3. Fakes a Gemini outage (a model name that does not exist) -> the answer must come from Groq.
  4. Full PolicyPilot question during the fake outage -> cited answer from Groq.
  5. Same question normally -> answer from Gemini (nothing changed when Gemini is fine).
"""
import os

from dotenv import load_dotenv

import policypilot.graph.answer_graph as answer_graph
from policypilot.graph import llm

load_dotenv()
QUESTION = "What is the cataract limit in ICICI Lombard Arogya Sanjeevani?"

print("=== 1. Groq models for your key ===")
from groq import Groq
models = sorted(m.id for m in Groq(api_key=os.environ["GROQ_API_KEY"]).models.list().data)
print(", ".join(models))
if llm.GROQ_MODEL not in models:
    raise SystemExit(f"GROQ_MODEL = {llm.GROQ_MODEL} -> NOT AVAILABLE. Add GROQ_MODEL=<one of the models above> to .env")
print(f"GROQ_MODEL = {llm.GROQ_MODEL} -> OK, available\n")

print("=== 2. Groq directly ===")
print(llm.call_groq("Reply in one short sentence.", "Say hello to PolicyPilot."), "\n")

print("=== 3. Fake Gemini outage ===")
text, used = llm.call_llm("Reply in one short sentence.", "Say hello.", gemini_model="no-such-model")
print(f"answered by: {used}  ->  {text}")
print("OK: fell back to Groq\n" if used.startswith("groq") else "XX: did not fall back\n")

print("=== 4. Full question during the fake outage ===")
real_call_llm = answer_graph.call_llm
answer_graph.call_llm = lambda system, prompt: real_call_llm(system, prompt, gemini_model="no-such-model")
result = answer_graph.ask(QUESTION)
print(f"answered by: {result['llm']}\n{result['answer']}")
print("sources:", [(s['number'], s['file_name'], s['page_start']) for s in result["sources"]], "\n")
answer_graph.call_llm = real_call_llm            # undo the fake outage

print("=== 5. Same question, Gemini working ===")
result = answer_graph.ask(QUESTION)
print(f"answered by: {result['llm']}\n{result['answer']}")
print("sources:", [(s['number'], s['file_name'], s['page_start']) for s in result["sources"]])