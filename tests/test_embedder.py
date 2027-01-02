"""D88: the embedding engine switch (PyTorch or ONNX) - with fake engines, so no model is downloaded."""
import pytest

from policypilot.ingest import embedder


class FakeEngine:
    def __init__(self):
        self.seen = []

    def embed(self, texts, batch_size=32):
        self.seen.extend(texts)
        return [[float(len(t)), 0.0, 1.0] for t in texts]


@pytest.fixture
def fake(monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(embedder, "_engines", {"onnx": engine, "torch": engine})
    return engine


def test_onnx_is_the_default_engine(monkeypatch):
    monkeypatch.delenv("EMBED_ENGINE", raising=False)
    monkeypatch.delenv("ONNX_MODEL", raising=False)
    assert embedder.engine_name() == "onnx" and embedder.onnx_variant() == "fp32"
    monkeypatch.setenv("EMBED_ENGINE", "TORCH")
    assert embedder.engine_name() == "torch"


def test_questions_get_the_bge_prefix_but_chunks_do_not(fake):
    embedder.embed_query("cataract limit?")
    embedder.embed_chunks([{"section": "Exclusions", "text": "cataract 24 months"}], "Star Health")
    assert fake.seen[0] == embedder.QUERY_PREFIX + "cataract limit?"
    assert fake.seen[1] == "Star Health | Exclusions\ncataract 24 months"       # same header as at indexing (D29)


def test_embed_chunks_stores_plain_lists(fake):
    chunks = embedder.embed_chunks([{"section": "", "text": "a"}, {"section": "", "text": "bb"}], "T")
    assert all(isinstance(c["embedding"], list) for c in chunks)


def test_engine_is_loaded_once(monkeypatch):
    created = []

    class Counting(FakeEngine):
        def __init__(self, *args):
            super().__init__()
            created.append(1)

    monkeypatch.setattr(embedder, "_engines", {})
    monkeypatch.setattr(embedder, "OnnxEngine", Counting)
    monkeypatch.setenv("EMBED_ENGINE", "onnx")
    embedder.embed_query("one")
    embedder.embed_query("two")
    assert len(created) == 1                                                      # loaded at startup, reused


def test_torch_is_only_imported_when_asked_for():
    """The Docker image has no PyTorch: importing the embedder must not import sentence_transformers."""
    import importlib
    import sys
    sys.modules.pop("policypilot.ingest.embedder", None)
    before = "sentence_transformers" in sys.modules
    importlib.import_module("policypilot.ingest.embedder")
    assert before or "sentence_transformers" not in sys.modules


def test_fp32_model_is_registered_with_bge_settings(monkeypatch):
    fastembed = pytest.importorskip("fastembed")
    registered = {}
    monkeypatch.setattr(fastembed.TextEmbedding, "list_supported_models", classmethod(lambda cls: []))
    monkeypatch.setattr(fastembed.TextEmbedding, "add_custom_model",
                        classmethod(lambda cls, **kw: registered.update(kw)))
    embedder.register_fp32_model()
    assert registered["model_file"] == "onnx/model.onnx" and registered["dim"] == 384
    assert registered["normalization"] is True and registered["pooling"].name == "CLS"
    assert registered["sources"].hf == "BAAI/bge-small-en-v1.5"
