"""Embeddings: turn text into 384 numbers with BAAI/bge-small-en-v1.5 (D88).

Two engines run the SAME model (same trained weights), chosen with EMBED_ENGINE in .env:
  onnx  (default)  fastembed + ONNX Runtime - small and fast; no PyTorch needed (Docker image, cloud)
  torch            sentence-transformers + PyTorch - the original engine (kept for the laptop and comparisons)

ONNX_MODEL chooses which ONNX file:
  fp32 (default)   BAAI's own full-precision export (onnx/model.onnx) - closest to the vectors stored in Supabase
  quantized        fastembed's smaller 8-bit version - ~2x smaller, slightly different numbers

The 3,406 stored chunk vectors were made with the torch engine. evaluation/compare_embeddings.py proves the
ONNX vectors are the same (cosine similarity) before anything is switched in production.
"""
import os

MODEL_NAME = "BAAI/bge-small-en-v1.5"   # free, runs locally, gives 384 numbers per text
DIM = 384
MAX_TOKENS = 512                        # bge reads at most 512 tokens; anything after that is ignored

# bge wants this sentence in front of QUESTIONS only (not in front of chunks)
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

FP32_ONNX = "BAAI/bge-small-en-v1.5-onnx-fp32"   # our name for BAAI's own ONNX file, registered in fastembed

_engines = {}
_tokenizer = None


def engine_name() -> str:
    return os.getenv("EMBED_ENGINE", "onnx").lower()


def onnx_variant() -> str:
    return os.getenv("ONNX_MODEL", "fp32").lower()


class TorchEngine:
    """The original engine: sentence-transformers on PyTorch."""
    name = "torch"

    def __init__(self):
        from sentence_transformers import SentenceTransformer   # imported only when this engine is used
        self.model = SentenceTransformer(MODEL_NAME)

    def embed(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        vectors = self.model.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                                    show_progress_bar=len(texts) > 100)
        return [v.tolist() for v in vectors]


class OnnxEngine:
    """fastembed + ONNX Runtime: the same model, no PyTorch."""
    name = "onnx"

    def __init__(self, variant: str | None = None):
        from fastembed import TextEmbedding                  # imported only when this engine is used
        variant = variant or onnx_variant()
        cache = os.getenv("FASTEMBED_CACHE_PATH")           # Docker keeps the model inside the image (/app/.fastembed)
        if variant == "quantized":
            self.model = TextEmbedding(MODEL_NAME, cache_dir=cache)
        else:
            register_fp32_model()
            self.model = TextEmbedding(FP32_ONNX, cache_dir=cache)
        self.variant = variant

    def embed(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        return [v.tolist() for v in self.model.embed(texts, batch_size=batch_size)]


def register_fp32_model():
    """Tell fastembed about BAAI's full-precision ONNX file (fastembed's own default is the 8-bit version)."""
    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType
    if any(m["model"] == FP32_ONNX for m in TextEmbedding.list_supported_models()):
        return
    TextEmbedding.add_custom_model(
        model=FP32_ONNX, pooling=PoolingType.CLS, normalization=True,   # bge: CLS token, vectors of length 1
        sources=ModelSource(hf=MODEL_NAME), dim=DIM, model_file="onnx/model.onnx",
        description="BAAI bge-small-en-v1.5, full-precision ONNX export", size_in_gb=0.13)


def load_engine(name: str | None = None):
    """Load an engine once and reuse it (loading takes a few seconds)."""
    name = name or engine_name()
    if name not in _engines:
        _engines[name] = TorchEngine() if name == "torch" else OnnxEngine()
    return _engines[name]


def get_model():
    """Kept for the API's startup call: loads the configured engine so the first question is not slow."""
    return load_engine()


def build_embedding_text(chunk: dict, doc_title: str) -> str:
    """Contextual header: tell the model which policy and which section this chunk is from."""
    return f"{doc_title} | {chunk['section']}\n{chunk['text']}"


def count_tokens(text: str) -> int:
    """bge's own tokenizer (the light `tokenizers` library, no PyTorch): used by the chunker's 450-token limit."""
    global _tokenizer
    if _tokenizer is None:
        from tokenizers import Tokenizer
        _tokenizer = Tokenizer.from_pretrained(MODEL_NAME)
    return len(_tokenizer.encode(text).ids)


def embed_chunks(chunks: list[dict], doc_title: str, batch_size: int = 32) -> list[dict]:
    """Add an 'embedding' (list of 384 numbers, length 1) to every chunk."""
    texts = [build_embedding_text(c, doc_title) for c in chunks]
    for chunk, vector in zip(chunks, load_engine().embed(texts, batch_size=batch_size)):
        chunk["embedding"] = vector
    return chunks


def embed_query(question: str) -> list[float]:
    """Turn a user question into 384 numbers (with the bge question prefix)."""
    return load_engine().embed([QUERY_PREFIX + question])[0]
