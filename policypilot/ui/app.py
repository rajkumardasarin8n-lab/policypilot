"""Step 4b: PolicyPilot chat screen (Streamlit).

The screen only talks to the API (POST /ask); it never imports the RAG code. So the API can move to
another server later and this file only needs a different API_URL.

Run (2 terminals):
  1. .venv\\Scripts\\python.exe -m uvicorn policypilot.api.main:app --reload
  2. .venv\\Scripts\\python.exe -m streamlit run policypilot/ui/app.py
Opens http://localhost:8501
"""
import os

import requests
import streamlit as st

API_URL = os.getenv("POLICYPILOT_API", "http://127.0.0.1:8000")
EXAMPLES = [
    "What is the cataract limit in ICICI Lombard Arogya Sanjeevani?",
    "What is the cataract limit in Arogya Sanjeevani?",
    "What is the waiting period for pre-existing diseases in Star Comprehensive?",
    "Are tyres covered in the ICICI Lombard miscellaneous vehicle policy?",
]

st.set_page_config(page_title="PolicyPilot", page_icon="🛡️", layout="centered")


# ---------- 1. Talk to the API ----------
def ask_api(question: str) -> dict:
    """Returns the API's JSON, or {"status": "error", "answer": "..."} so the screen never crashes."""
    try:
        response = requests.post(f"{API_URL}/ask", json={"question": question}, timeout=120)
        if response.status_code == 200:
            return response.json()
        if response.status_code == 422:
            return {"status": "error", "answer": "Please type a question of 3 to 500 characters."}
        if response.status_code == 429:                 # rate limit (D89): a friendly warning, not an error
            return {"status": "not_found", "answer": response.json().get("detail", "Too many questions - please wait.")}
        detail = response.json().get("detail", response.text)
        return {"status": "error", "answer": f"The answer service is unavailable right now ({response.status_code}): {detail}"}
    except requests.exceptions.ConnectionError:
        return {"status": "error", "answer": "Cannot reach the answer service. If the demo was idle, it is waking up "
                                             "(free hosting sleeps) - please try again in a minute."}
    except requests.exceptions.Timeout:
        return {"status": "error", "answer": "The API took longer than 2 minutes. Please try again."}


def api_is_up() -> bool:
    try:
        return requests.get(f"{API_URL}/health", timeout=3).status_code == 200
    except requests.exceptions.RequestException:
        return False


# ---------- 2. Memory of this browser tab (Streamlit re-runs the whole file on every click) ----------
if "messages" not in st.session_state:
    st.session_state.messages = []      # [{"role": "user"/"assistant", "content": str, "result": dict}]
if "pending" not in st.session_state:
    st.session_state.pending = None     # a question chosen by a button, asked on this run


# ---------- 3. Sidebar ----------
with st.sidebar:
    st.header("🛡️ PolicyPilot")
    st.caption("Answers only from the indexed insurance documents, with page citations.")
    if api_is_up():
        st.success("API connected")
    else:
        st.warning("Answer service is waking up or unreachable. On free hosting the first question "
                   "after a quiet period can take about a minute.")
    st.subheader("Try an example")
    for i, example in enumerate(EXAMPLES):
        if st.button(example, key=f"example_{i}", use_container_width=True):
            st.session_state.pending = example
    if st.button("Clear chat", type="secondary"):
        st.session_state.messages = []
        st.rerun()


# ---------- 4. Show one answer ----------
def show_result(result: dict, index: int, original_question: str, is_latest: bool):
    status = result.get("status")
    if status == "error":
        st.error(result["answer"])
        return
    if status == "not_found":
        st.warning(result["answer"])
    elif status == "out_of_scope":                    # D76 guardrail: off-topic or prompt injection
        st.info(result["answer"])
    else:
        st.markdown(result["answer"])

    if status == "clarify" and is_latest:           # buttons only under the newest message
        st.caption("Choose the insurer:")
        columns = st.columns(3)
        for n, insurer in enumerate(result.get("clarify_insurers", [])):
            if columns[n % 3].button(insurer, key=f"clarify_{index}_{n}", use_container_width=True):
                st.session_state.pending = f"{original_question.rstrip(' ?')} ({insurer})?"

    if result.get("version_options") and is_latest:      # D74: answer from one version only
        st.caption("Answer from one version only:")
        for n, option in enumerate(result["version_options"]):
            uin = option.rsplit("(UIN ", 1)[-1].rstrip(")")
            if st.button(option, key=f"version_{index}_{n}", use_container_width=True):
                st.session_state.pending = f"{original_question.rstrip(' ?')} (UIN {uin})?"

    if result.get("sources"):
        with st.expander(f"Sources ({len(result['sources'])})"):
            for s in result["sources"]:
                pages = f"p. {s['page_start']}" if s["page_start"] == s["page_end"] else f"pp. {s['page_start']}-{s['page_end']}"
                st.markdown(f"**[{s['number']}]** {s['document']} — {pages}  \n"
                            f"<small>{s.get('section') or ''} · `{s.get('file_name') or ''}`</small>",
                            unsafe_allow_html=True)

    details = [f"{result.get('time_ms', 0) / 1000:.1f} s"]
    if result.get("llm"):
        details.insert(0, result["llm"])
    st.caption(" · ".join(details))


# ---------- 5. Chat history ----------
st.title("PolicyPilot")
st.caption("Ask about health, motor and life insurance policies. Name the insurer for the most precise answer.")

last = len(st.session_state.messages) - 1
for i, message in enumerate(st.session_state.messages):
    with st.chat_message(message["role"]):
        if message["role"] == "user":
            st.markdown(message["content"])
        else:
            show_result(message["result"], i, st.session_state.messages[i - 1]["content"], is_latest=(i == last))


# ---------- 6. New question: typed, or chosen by a button ----------
typed = st.chat_input("Ask a question about a policy...")
question = typed or st.session_state.pending
st.session_state.pending = None

if question:
    st.session_state.messages.append({"role": "user", "content": question})
    with st.spinner("Searching the policy documents..."):
        result = ask_api(question)
    st.session_state.messages.append({"role": "assistant", "content": result["answer"], "result": result})
    st.rerun()                          # redraw the history, now including the new question and answer
