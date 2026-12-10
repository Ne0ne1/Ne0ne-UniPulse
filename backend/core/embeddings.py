"""Stage 2A: 100% local text embeddings (FastEmbed ONNX with instant offline TF-IDF fallback)."""

from __future__ import annotations

import os
from typing import Optional

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

_FASTEMBED_MODEL = None
_FASTEMBED_TRIED = False


def _get_fastembed_model():
    """Load local FastEmbed ONNX multilingual model if enabled and available locally."""
    global _FASTEMBED_MODEL, _FASTEMBED_TRIED
    if _FASTEMBED_TRIED:
        return _FASTEMBED_MODEL
    _FASTEMBED_TRIED = True

    if os.getenv("UNIPULSE_USE_FASTEMBED", "0") != "1":
        # Default to instant zero-download TF-IDF unless UNIPULSE_USE_FASTEMBED=1 is set
        return None
    try:
        from fastembed import TextEmbedding

        _FASTEMBED_MODEL = TextEmbedding(
            model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
        )
    except Exception:
        _FASTEMBED_MODEL = None
    return _FASTEMBED_MODEL


def compute_similarity_matrix(texts: list[str]) -> np.ndarray:
    """Return NxN cosine similarity matrix in [0, 1], 100% locally with zero external API calls."""
    n = len(texts)
    if n == 0:
        return np.zeros((0, 0), dtype=np.float32)
    if n == 1:
        return np.ones((1, 1), dtype=np.float32)

    model = _get_fastembed_model()
    if model is not None:
        try:
            vecs = np.vstack(list(model.embed(texts))).astype(np.float32)
            norms = np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8
            vecs = vecs / norms
            sim = np.clip(vecs @ vecs.T, 0.0, 1.0)
            return sim
        except Exception:
            pass

    # Fast local hybrid word + char_wb TF-IDF (resilient to Russian morphology & typos!)
    word_vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True)
    char_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=1, sublinear_tf=True)
    try:
        w_mat = word_vec.fit_transform(texts)
        c_mat = char_vec.fit_transform(texts)
        sim = 0.55 * cosine_similarity(w_mat) + 0.45 * cosine_similarity(c_mat)
        return np.clip(sim.astype(np.float32), 0.0, 1.0)
    except ValueError:
        return np.eye(n, dtype=np.float32)


def rank_texts(query: str, corpus: list[str]) -> list[float]:
    """Compute local cosine similarity scores between one query and a list of documents."""
    if not corpus:
        return []
    mat = compute_similarity_matrix([query] + corpus)
    return [float(mat[0, i + 1]) for i in range(len(corpus))]
