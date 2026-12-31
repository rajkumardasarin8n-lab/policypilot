from typing import TypedDict 
from google import genai
from dotenv import load_dotenv
from langgraph.graph import StateGraph, START , END

load_dotenv()
client = genai.Client()

class State(TypedDict):
    question: str
    answer: str

def ask_llm(state: State) -> State:
    response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=state["question"]
    ) 
    return {"answer": response.text}

builder = StateGraph(State)
builder.add_node("ask_llm", ask_llm)
builder.add_edge(START, "ask_llm")
builder.add_edge("ask_llm", END)
graph = builder.compile()

result = graph.invoke({"question": "What is a capital of Telangana?"})
print(result["answer"])