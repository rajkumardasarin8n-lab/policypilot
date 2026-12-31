from sentence_transformers import SentenceTransformer

MODEL_NAME = "BAAI/bge-small-en-v1.5"   # free, runs on your laptop, gives 384 numbers per text
MAX_TOKENS = 512                        # bge reads at most 512 tokens; anything after that is ignored

# bge wants this sentence in front of QUESTIONS only (not in front of chunks)
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_model = None


def get_model():
    """Load the model once and reuse it (loading takes a few seconds)."""
    global _model
    if _model is None:
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def build_embedding_text(chunk: dict, doc_title: str) -> str:
    """Contextual header: tell the model which policy and which section this chunk is from."""
    return f"{doc_title} | {chunk['section']}\n{chunk['text']}"


def count_tokens(text: str) -> int:
    return len(get_model().tokenizer.encode(text))


def embed_chunks(chunks: list[dict], doc_title: str, batch_size: int = 32) -> list[dict]:
    """Add an 'embedding' (list of 384 numbers) to every chunk."""
    texts = [build_embedding_text(c, doc_title) for c in chunks]
    vectors = get_model().encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=True,   # makes every vector length 1, so cosine similarity = simple dot product
        show_progress_bar=True,
    )
    for chunk, vector in zip(chunks, vectors):
        chunk["embedding"] = vector.tolist()
    return chunks


def embed_query(question: str) -> list[float]:
    """Turn a user question into 384 numbers (with the bge question prefix)."""
    vector = get_model().encode(QUERY_PREFIX + question, normalize_embeddings=True)
    return vector.tolist()