"""BM25, word TF-IDF, and character TF-IDF over normalized ICD titles."""

from __future__ import annotations

import math
from collections import Counter, defaultdict

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from coder.catalogue import Category
from coder.textnorm import STOP, Normalizer

# Standard published defaults. Not fitted on the development notes.
BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60


class BM25Index:
    def __init__(self, docs: list[list[str]], codes: list[str]) -> None:
        self.codes = codes
        self.k1 = BM25_K1
        self.b = BM25_B
        self.n = len(docs)
        self.dl = [len(doc) for doc in docs]
        self.avgdl = (sum(self.dl) / self.n) if self.n else 1.0
        df: Counter[str] = Counter()
        inverted: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, doc in enumerate(docs):
            tf = Counter(doc)
            for term, freq in tf.items():
                df[term] += 1
                inverted[term].append((i, freq))
        self.inverted = dict(inverted)
        self.idf = {
            term: math.log(1.0 + (self.n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def search(self, query_tokens: list[str], k: int = 50) -> list[tuple[str, float]]:
        scores: dict[int, float] = {}
        seen = set()
        for term in query_tokens:
            if term in seen:
                continue
            seen.add(term)
            postings = self.inverted.get(term)
            if not postings:
                continue
            idf = self.idf[term]
            for doc_i, freq in postings:
                denom = freq + self.k1 * (1.0 - self.b + self.b * self.dl[doc_i] / self.avgdl)
                scores[doc_i] = scores.get(doc_i, 0.0) + idf * freq * (self.k1 + 1.0) / denom
        ranked = sorted(scores.items(), key=lambda item: (-item[1], self.codes[item[0]]))
        return [(self.codes[i], score) for i, score in ranked[:k] if score > 0]


def reciprocal_rank_fusion(
    rankings: list[list[str]],
    *,
    k_const: int = RRF_K,
    topn: int = 50,
) -> list[str]:
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, code in enumerate(ranking, start=1):
            scores[code] += 1.0 / (k_const + rank)
    ordered = sorted(scores, key=lambda code: (-scores[code], code))
    return ordered[:topn]


class TitleRetriever:
    """Three lexical views of the same normalized title strings."""

    def __init__(self, categories: list[Category], normalizer: Normalizer) -> None:
        self.codes = [item.code for item in categories]
        self.titles = {
            item.code: normalizer.normalize(item.title, expand_abbrev=False)
            for item in categories
        }
        title_strings = [self.titles[code] for code in self.codes]
        tokenized = [normalizer.tokens(text) for text in title_strings]
        self.bm25_index = BM25Index(tokenized, self.codes)
        self.normalizer = normalizer
        self.word_vectorizer = TfidfVectorizer(
            analyzer="word",
            ngram_range=(1, 2),
            token_pattern=r"[a-z0-9]+",
            stop_words=list(STOP),
            sublinear_tf=False,
            norm="l2",
            dtype=np.float32,
        )
        self.char_vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(3, 5),
            sublinear_tf=False,
            norm="l2",
            min_df=1,
            dtype=np.float32,
        )
        self.word_matrix = self.word_vectorizer.fit_transform(title_strings)
        self.char_matrix = self.char_vectorizer.fit_transform(title_strings)

    def _vector_search(self, vectorizer, matrix, query: str, k: int) -> list[tuple[str, float]]:
        if not query.strip():
            return []
        query_vec = vectorizer.transform([query])
        scores = matrix.dot(query_vec.T)
        array = np.asarray(scores.toarray()).ravel()
        positive = np.flatnonzero(array > 0)
        if positive.size == 0:
            return []
        order = sorted(positive.tolist(), key=lambda i: (-float(array[i]), self.codes[i]))
        return [(self.codes[i], float(array[i])) for i in order[:k]]

    def bm25(self, normalized_query: str, k: int = 50) -> list[tuple[str, float]]:
        return self.bm25_index.search(self.normalizer.tokens(normalized_query), k=k)

    def word_tfidf(self, normalized_query: str, k: int = 50) -> list[tuple[str, float]]:
        return self._vector_search(self.word_vectorizer, self.word_matrix, normalized_query, k)

    def char_tfidf(self, normalized_query: str, k: int = 50) -> list[tuple[str, float]]:
        return self._vector_search(self.char_vectorizer, self.char_matrix, normalized_query, k)

    def fuse(self, normalized_query: str, k: int = 50, pool: int = 100) -> list[str]:
        rankings = [
            [code for code, _ in self.bm25(normalized_query, k=pool)],
            [code for code, _ in self.word_tfidf(normalized_query, k=pool)],
            [code for code, _ in self.char_tfidf(normalized_query, k=pool)],
        ]
        return reciprocal_rank_fusion(rankings, topn=k)
