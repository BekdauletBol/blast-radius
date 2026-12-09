"""Local embeddings (no API key): fastembed + BAAI/bge-small-en-v1.5 (384 dims, ~67 MB, cached once)."""
from __future__ import annotations

from functools import lru_cache

MODEL_NAME = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
# bge models are trained with this instruction prefix for retrieval queries (not for documents).
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


@lru_cache(maxsize=1)
def _model():
    from fastembed import TextEmbedding

    return TextEmbedding(MODEL_NAME)


def function_text(fn) -> str:
    """What a function 'means': qualified name, signature, docstring, start of the body."""
    body = "\n".join(fn.source.splitlines()[1:10])
    return f"{fn.id}{fn.signature}\n{fn.doc[:300]}\n{body}"[:800]


def embed_documents(texts: list[str], log=None) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), 64):
        out += [v.tolist() for v in _model().embed(texts[i:i + 64], batch_size=16)]
        if log:
            log(f"  embedded {len(out)}/{len(texts)}")
    return out


def embed_query(text: str) -> list[float]:
    return next(iter(_model().embed([QUERY_PREFIX + text]))).tolist()
