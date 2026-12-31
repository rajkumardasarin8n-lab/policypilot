text="""Cataract surgery is covered after a waiting period of 2 years from policy start.
Dental treatment is not covered unless it is required due to an accident.
Maternity expenses are covered after a waiting period of 3 years, up to Rs 50,000.
Pre-existing diseases are covered after 4 years of continuous coverage."""

def chuck_text(text:str, size:int, overlap:int) -> list[str] :
    chunks=[]
    start=0
    while start < len(text):
        chunks.append(text[start:start+size])
        start = start+size-overlap  
    return chunks

chunks = chuck_text(text, 100, 20)

def chunk_by_line(text:str)-> list[str]:
    return [line.strip() for line in text.split("\n") if line.strip()]

for i, c in enumerate(chunk_by_line(text)):
    print(f"----chunk{i}---")
    print(c)