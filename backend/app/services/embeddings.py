"""Embeddings for story clustering.

Uses Gemini embeddings when a key is set. Without a key (local dev / tests) it falls back to a
deterministic hashed bag-of-words vector, which is good enough to group near-identical headlines.
"""

from __future__ import annotations

import hashlib
import logging
import re

import numpy as np

from app.config import get_settings

log = logging.getLogger(__name__)
_WORD = re.compile(r"[a-z0-9]+")
STOP = set(
    "a an the and or but of to in on for with at by from as is are was were be been it its this that "
    "after before over into about says said new will has have had not their they he she his her we you".split()
)


def hashed_embedding(text: str, dim: int) -> list[float]:
    vec = np.zeros(dim, dtype=np.float32)
    words = [w for w in _WORD.findall(text.lower()) if w not in STOP and len(w) > 2]
    grams = words + [f"{a}_{b}" for a, b in zip(words, words[1:])]
    for g in grams:
        h = int(hashlib.md5(g.encode()).hexdigest(), 16)
        vec[h % dim] += 1.0 if (h >> 64) & 1 else -1.0
    norm = float(np.linalg.norm(vec))
    return (vec / norm).tolist() if norm else vec.tolist()


def embed_texts(texts: list[str]) -> tuple[list[list[float]], str]:
    s = get_settings()
    if s.gemini_keys:
        try:
            from app.services.llm.router import get_router

            return get_router().providers["gemini"].embed(texts), "gemini"
        except Exception as e:  # noqa: BLE001
            log.warning("Gemini embeddings failed, using local fallback: %s", e)
    return [hashed_embedding(t, s.embedding_dim) for t in texts], "local"


def cosine(a, b) -> float:
    a, b = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if not na or not nb:
        return 0.0
    return float(a @ b / (na * nb))


def mean_vector(vectors) -> list[float]:
    m = np.mean(np.asarray(vectors, dtype=np.float32), axis=0)
    n = float(np.linalg.norm(m))
    return (m / n).tolist() if n else m.tolist()


def weighted_centroid(centroid, count: int, vec) -> list[float]:
    """Add one vector to a (normalized) centroid that already averages `count` vectors."""
    m = (np.asarray(centroid, dtype=np.float32) * count + np.asarray(vec, dtype=np.float32)) / (count + 1)
    n = float(np.linalg.norm(m))
    return (m / n).tolist() if n else m.tolist()


def similarity_threshold(provider: str) -> float:
    # Hashed vectors are much sparser than neural ones, so they need a lower bar.
    return get_settings().cluster_similarity if provider == "gemini" else 0.35
