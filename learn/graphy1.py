from typing import TypedDict
from langgraph.graph import StateGraph, START, END


class State(TypedDict):
    question:str
    answer:str

def answer_node(state : State) -> dict:
    return {"answer": f"you asked : {state['question']}"}

builder = StateGraph(State)
builder.add_node("answer", answer_node)
builder.add_edge(START,"answer")
builder.add_edge("answer",END)
graph = builder.compile()


print(graph.invoke({"question": "Is cataract surgery covered?"}))