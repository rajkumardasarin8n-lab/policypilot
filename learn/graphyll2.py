from typing import TypedDict 
from google import genai
from dotenv import load_dotenv
from langgraph.graph import StateGraph, START , END

load_dotenv()
client = genai.Client()

class State(TypedDict):
    question:str
    content:str
    answer:str

def retrieve(state:State) -> State:
    policy_text = "dental treatment is covered after a waiting period of 2 years from policy start."
    return {"content": policy_text}

def generate(state:State) -> State:
    prompt = f"""Answer using ONLY this policy text. If the answer isn't there, say "Not found in policy."
     Policy text: {state["content"]} question: {state["question"]}"""
    response = client.models.generate_content(
    model="gemini-3.5-flash-lite",contents=prompt
    )   
    return {"answer": response.text}

builder = StateGraph(State)
builder.add_node("retrieve", retrieve)
builder.add_node("generate", generate)      
builder.add_edge(START, "retrieve")
builder.add_edge("retrieve", "generate")
builder.add_edge("generate", END)
graph = builder.compile()

result = graph.invoke({"question": "Is cataract surgery covered?"})
print(result["answer"])

result = graph.invoke({"question": "Is dental treatment covered?"})
print(result["answer"])