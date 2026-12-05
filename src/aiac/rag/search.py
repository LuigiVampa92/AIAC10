"""Exact cosine ranking over a local JSON index."""

import math
from typing import Any


def search(chunks: list[dict[str, Any]], vector: list[float], k: int = 5) -> list[dict[str, Any]]:
    if not vector or not all(math.isfinite(v) for v in vector):
        raise ValueError("Некорректный поисковый вектор.")
    norm = math.sqrt(sum(v * v for v in vector))
    if not norm:
        raise ValueError("Нулевой поисковый вектор.")
    ranked = []
    for chunk in chunks:
        embedding = chunk.get("embedding", [])
        if len(embedding) != len(vector) or not all(math.isfinite(v) for v in embedding):
            raise ValueError("Размерность или значения индекса некорректны.")
        denominator = norm * math.sqrt(sum(v * v for v in embedding))
        if not denominator:
            raise ValueError("Нулевой вектор в индексе.")
        score = sum(a * b for a, b in zip(vector, embedding, strict=True)) / denominator
        ranked.append({**chunk, "score": score})
    return sorted(ranked, key=lambda item: (-item["score"], item["chunk_id"]))[:k]
