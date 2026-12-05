"""Day 23: retrieval experiment across both chunking strategies."""

import json
from typing import Any
from uuid import uuid4

from aiac.config import ROOT, Settings
from aiac.llm.client import ModelError, generate
from aiac.llm.embeddings import embed
from aiac.rag.hybrid import fusion, lexical
from aiac.rag.search import search
from aiac.tasks.week_05.day_02 import INDEX, questions

OUTPUT = ROOT / "data/week_05/day_03"


def relevant(chunk: dict[str, Any], reference: dict[str, Any]) -> bool:
    return bool(
        chunk["file"] == reference["file"]
        and chunk["start"] <= reference["evidence_start"]
        and chunk["end"] >= reference["evidence_end"]
    )


async def experiment(
    settings: Settings, threshold: float, before: int, after: int
) -> dict[str, Any]:
    if not -1 <= threshold <= 1 or not 1 <= after <= before <= 20:
        raise ModelError("Проверьте порог и top-K: 1 ≤ после ≤ до ≤ 20.")
    if settings.aiac_llm_mode != "live":
        raise ModelError("Эксперимент требует live. API не вызывался.")
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    report: dict[str, Any] = {
        "threshold": threshold,
        "before": before,
        "after": after,
        "model": settings.aiac_llm_model,
        "embedding_model": index["embedding_model"],
        "rows": [],
    }
    destination = OUTPUT / uuid4().hex
    destination.mkdir(parents=True)
    for reference in questions():
        query = reference["question"]
        rewritten = await generate(
            "Перепиши вопрос по роману «Граф Монте-Кристо» в короткий поисковый запрос. "
            "Не отвечай, не добавляй факты. Верни только запрос.\n" + query,
            settings,
        )
        if not rewritten.text.strip() or len(rewritten.text) > 2000:
            raise ModelError("Модель вернула некорректный поисковый запрос.")
        vectors: dict[str, Any] = {
            "versions": {"queries": {"chunks": [{"text": query}, {"text": rewritten.text}]}}
        }
        await embed(vectors, settings, index["embedding_model"])
        embeddings = vectors["versions"]["queries"]["chunks"]
        for strategy, version in index["versions"].items():
            chunks = version["chunks"]
            initial = search(chunks, embeddings[0]["embedding"], before)
            rewritten_hits = search(chunks, embeddings[1]["embedding"], before)
            variants = {
                "vector": initial[:after],
                "filtered": [c for c in initial if c["score"] >= threshold][:after],
                "hybrid": fusion(initial, lexical(chunks, query, before), after),
                "rewrite": rewritten_hits[:after],
            }
            for variant, hits in variants.items():
                report["rows"].append(
                    {
                        "question_id": reference["id"],
                        "question": query,
                        "rewrite": rewritten.text,
                        "strategy": strategy,
                        "variant": variant,
                        "hit": any(relevant(c, reference) for c in hits),
                        "non_reference": sum(not relevant(c, reference) for c in hits),
                        "chunks": [{k: v for k, v in c.items() if k != "embedding"} for c in hits],
                    }
                )
        report["completed_questions"] = reference["id"]
        (destination / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    report["saved_to"] = str(destination)
    return report
