"""BM25 lexical retrieval and reciprocal rank fusion, without dependencies."""

import math
import re
from collections import Counter
from typing import Any


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def lexical(chunks: list[dict[str, Any]], query: str, k: int) -> list[dict[str, Any]]:
    documents = [Counter(words(c["text"])) for c in chunks]
    lengths = [sum(d.values()) for d in documents]
    average = sum(lengths) / max(len(lengths), 1)
    result = []
    for chunk, counts, length in zip(chunks, documents, lengths, strict=True):
        score = 0.0
        for term in set(words(query)):
            frequency = counts[term]
            df = sum(term in d for d in documents)
            if frequency and average:
                idf = math.log(1 + (len(chunks) - df + 0.5) / (df + 0.5))
                score += (
                    idf * frequency * 2.5 / (frequency + 1.5 * (0.25 + 0.75 * length / average))
                )
        if score > 0:
            result.append({**chunk, "score": score})
    return sorted(result, key=lambda c: (-c["score"], c["chunk_id"]))[:k]


def fusion(a: list[dict[str, Any]], b: list[dict[str, Any]], k: int) -> list[dict[str, Any]]:
    scores: dict[str, float] = {}
    entries = {}
    for rows in (a, b):
        for rank, chunk in enumerate(rows, 1):
            key = chunk["chunk_id"]
            entries[key] = chunk
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
    keys = sorted(scores, key=lambda key: (-scores[key], key))[:k]
    return [{**entries[key], "score": scores[key]} for key in keys]
