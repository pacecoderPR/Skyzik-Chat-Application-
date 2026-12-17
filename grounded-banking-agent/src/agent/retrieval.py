"""Hybrid retrieval over the policy chunks.

Two scorers that fail in opposite ways, fused into one ranking:
  * BM25 (this file, below) — literal keyword matching. Strong on rare, exact
    terms (a product name, "Singapore", a doc id); blind to paraphrase.
  * Dense embeddings (added next) — meaning matching. Strong on paraphrase;
    can be fuzzy on rare proper nouns.

BM25 is implemented here in ~25 lines of numpy rather than pulled from a library,
so it runs without extra dependencies and every line is auditable.
"""
from __future__ import annotations

import math
import re
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np

from . import config
from .corpus import Chunk


# --- tokenisation ----------------------------------------------------------
# Lowercase and keep alphanumeric runs. 'POL-FEE-007' -> ['pol','fee','007'];
# 'annual fee?' -> ['annual','fee']. No stopword list: BM25's IDF already
# downweights words that appear in many documents.
_WORD = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _WORD.findall(text.lower())


# --- BM25 ------------------------------------------------------------------
class BM25:
    """Okapi BM25. k1 controls term-frequency saturation; b controls how much
    document length is normalised. 1.5 / 0.75 are the standard defaults.
    """

    def __init__(self, corpus_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.N = len(corpus_tokens)
        self.doc_len = np.array([len(d) for d in corpus_tokens], dtype=float)
        self.avgdl = float(self.doc_len.mean()) if self.N else 0.0
        self.tf = [Counter(d) for d in corpus_tokens]       # per-doc term counts

        # document frequency: how many docs contain each term
        df: dict[str, int] = {}
        for doc in corpus_tokens:
            for term in set(doc):
                df[term] = df.get(term, 0) + 1
        # IDF with BM25's +0.5 smoothing: rarer term -> higher weight
        self.idf = {
            term: math.log(1 + (self.N - n + 0.5) / (n + 0.5))
            for term, n in df.items()
        }

    def scores(self, query: str) -> np.ndarray:
        """Return a BM25 score per document for the query."""
        q_terms = tokenize(query)
        out = np.zeros(self.N)
        for i in range(self.N):
            tf_i = self.tf[i]
            # length-normalisation denominator term, same for every query word
            norm = self.k1 * (1 - self.b + self.b * self.doc_len[i] / self.avgdl)
            s = 0.0
            for term in q_terms:
                freq = tf_i.get(term, 0)
                if not freq:
                    continue
                s += self.idf.get(term, 0.0) * (freq * (self.k1 + 1)) / (freq + norm)
            out[i] = s
        return out


# --- Dense embeddings ------------------------------------------------------
class DenseUnavailable(RuntimeError):
    """Raised when the MiniLM embedding model cannot be loaded. Retrieval then
    runs BM25-only, which we log — rather than substituting TF-IDF, which is
    another lexical method and so adds redundancy to BM25, not a semantic
    complement.
    """


class DenseIndex:
    """Meaning-based scoring via cosine similarity of MiniLM embeddings.

    MiniLM only, by design. Fusing BM25 with a *semantic* scorer is what makes
    the hybrid worthwhile; a second lexical scorer would not. So if the model
    is unavailable we raise and let the caller degrade to BM25-only.
    """

    def __init__(self, texts: list[str], model_name: str | None = None):
        try:
            from sentence_transformers import SentenceTransformer
        except Exception as exc:  # not installed
            raise DenseUnavailable(f"sentence-transformers not importable: {exc}") from exc
        try:
            self._model = SentenceTransformer(model_name or config.ST_MODEL)
        except Exception as exc:  # e.g. model download blocked
            raise DenseUnavailable(f"could not load {config.ST_MODEL}: {exc}") from exc
        # normalize_embeddings=True -> cosine similarity is a plain dot product
        self.matrix = self._model.encode(list(texts), normalize_embeddings=True)

    def scores(self, query: str) -> np.ndarray:
        q = self._model.encode([query], normalize_embeddings=True)[0]
        return self.matrix @ q                 # (N x d) @ (d,) -> (N,) cosine sims


def try_build_dense(texts: list[str], model_name: str | None = None) -> "DenseIndex | None":
    """Build a DenseIndex, or return None if MiniLM is unavailable so the
    retriever can run BM25-only. The None case is logged, not silently hidden.
    """
    try:
        return DenseIndex(texts, model_name)
    except DenseUnavailable as exc:
        warnings.warn(f"{exc}; retrieval will run BM25-only (lexical)")
        return None


# --- Fusion + the hybrid retriever ----------------------------------------
def rrf_fuse(rankings: list[list[int]], k: int) -> dict[int, float]:
    """Reciprocal Rank Fusion. Each ranking is a list of chunk indices ordered
    best-first. An item at rank r (1-based) earns 1/(k+r); scores sum across
    rankings. Uses rank, not raw score, so differently-scaled scorers combine.
    """
    fused: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, idx in enumerate(ranking, start=1):
            fused[idx] += 1.0 / (k + rank)
    return fused


@dataclass
class RetrievalHit:
    chunk: Chunk
    score: float                  # fused RRF score
    bm25: float                   # raw BM25 score (for traces / grounding checks)
    dense: float | None           # raw cosine score, or None when BM25-only


class HybridRetriever:
    """corpus chunks -> BM25 (+ MiniLM when available) -> RRF -> top-k.

    Non-authoritative chunks (POL-OPS-012) are excluded from ranking by default,
    so the injection file can never be served as grounding.
    """

    def __init__(self, chunks: list[Chunk], k: int = config.RRF_K):
        self.chunks = chunks
        self.k = k
        self.bm25 = BM25([tokenize(c.text) for c in chunks])
        self.dense = try_build_dense([c.text for c in chunks])

    @property
    def dense_enabled(self) -> bool:
        return self.dense is not None

    def retrieve(self, query: str, top_k: int = config.RETRIEVAL_TOP_K,
                 authoritative_only: bool = True) -> list[RetrievalHit]:
        candidates = [i for i, c in enumerate(self.chunks)
                      if c.authoritative or not authoritative_only]

        bm_scores = self.bm25.scores(query)
        rankings = [sorted(candidates, key=lambda i: bm_scores[i], reverse=True)]

        dense_scores = None
        if self.dense is not None:
            dense_scores = self.dense.scores(query)
            rankings.append(sorted(candidates, key=lambda i: dense_scores[i], reverse=True))

        fused = rrf_fuse(rankings, self.k)
        order = sorted(fused, key=lambda i: fused[i], reverse=True)[:top_k]
        return [
            RetrievalHit(
                chunk=self.chunks[i],
                score=fused[i],
                bm25=float(bm_scores[i]),
                dense=(float(dense_scores[i]) if dense_scores is not None else None),
            )
            for i in order
        ]
