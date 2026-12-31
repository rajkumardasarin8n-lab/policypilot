from sentence_transformers import CrossEncoder

RERANK_MODEL = "BAAI/bge-reranker-base"   # free, runs on your laptop (~1 GB download, one time)

_reranker = None


def get_reranker():
    """Load the reranker once and reuse it."""
    global _reranker
    if _reranker is None:
        _reranker = CrossEncoder(RERANK_MODEL, max_length=512)
    return _reranker


def rerank(question: str, hits: list[dict], top_n: int = 5) -> list[dict]:
    """Read the question and each chunk TOGETHER and score how well the chunk answers it.
    (The embedding model compared two separate lists of numbers; the reranker reads both texts at once,
    which is slower but much more precise. That is why we only give it the top 20, not all chunks.)"""
    if not hits:
        return []
    pairs = [(question, f"{h['section_title']}\n{h['content']}") for h in hits]   # section helps: standard vs buy-back
    scores = get_reranker().predict(pairs, batch_size=8)
    for hit, score in zip(hits, scores):
        hit["rerank_score"] = float(score)
    return sorted(hits, key=lambda h: h["rerank_score"], reverse=True)[:top_n]