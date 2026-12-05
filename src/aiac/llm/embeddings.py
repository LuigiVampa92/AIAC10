"""Bounded embeddings adapter, independent of the chat model."""

import asyncio
import math
from typing import Any

from openai import APIError, AsyncOpenAI

from aiac.config import Settings
from aiac.llm.client import ModelError, provider_error_message


async def embed(report: dict[str, Any], settings: Settings, model: str) -> None:
    if model not in {"text-embedding-3-small", "text-embedding-3-large"}:
        raise ModelError("Выберите поддерживаемую модель эмбеддингов.")
    if settings.aiac_llm_mode != "live" or settings.aiac_llm_provider != "openai":
        raise ModelError("Эмбеддинги требуют режима live и провайдера openai.")
    if not settings.openai_api_key:
        raise ModelError("Для эмбеддингов нужен OPENAI_API_KEY.")
    chunks = [c for v in report["versions"].values() for c in v["chunks"]]
    if len(chunks) > 300 or any(len(c["text"]) > 12_000 for c in chunks):
        raise ModelError("Превышен предел корпуса для одного запуска.")
    tokens = 0
    try:
        async with (
            asyncio.timeout(180),
            AsyncOpenAI(
                api_key=settings.openai_api_key.get_secret_value(), timeout=30, max_retries=0
            ) as client,
        ):
            for start in range(0, len(chunks), 32):
                batch = chunks[start : start + 32]
                response = await client.embeddings.create(
                    model=model, input=[c["text"] for c in batch], encoding_format="float"
                )
                rows = sorted(response.data, key=lambda item: item.index)
                if [r.index for r in rows] != list(range(len(batch))):
                    raise ModelError("API вернул неполный набор эмбеддингов.")
                for chunk, row in zip(batch, rows, strict=True):
                    if not row.embedding or not all(math.isfinite(v) for v in row.embedding):
                        raise ModelError("API вернул некорректный эмбеддинг.")
                    chunk["embedding"] = row.embedding
                tokens += response.usage.total_tokens
    except APIError as exc:
        raise ModelError(provider_error_message(exc)) from exc
    except TimeoutError as exc:
        raise ModelError("Истёк срок индексации. Автоматического повтора нет.") from exc
    report["embedding_model"] = model
    report["embedding_tokens"] = tokens
