"""Day 11: explicit memory writes, context selection and recall probes."""

import asyncio
import json
from typing import Any, Literal

from pydantic import Field

from aiac.agents.branches import current
from aiac.agents.storage import Conversation, JsonHistory
from aiac.agents.strategies import parse_facts
from aiac.config import ROOT, Settings
from aiac.llm import reasoning, tokens
from aiac.llm.client import ModelError
from aiac.tasks.week_02 import day_05 as day_10

STORE_ROOT = ROOT / "data" / "week_03" / "day_01"
WINDOW = 6
MAX_PROMPT_CHARS = 32_000
OUTPUT_LIMIT = 1024
MAX_PROBES = 20
Layer = Literal["short", "working", "long_term"]
Action = Literal[
    "remember",
    "ask",
    "note",
    "fact",
    "import",
    "clear_short",
    "clear_working",
    "clear_long_term",
]
LAYERS: tuple[Layer, ...] = ("short", "working", "long_term")
CLEAR: dict[str, Layer] = {
    "clear_short": "short",
    "clear_working": "working",
    "clear_long_term": "long_term",
}
LABELS = {"short": "Краткосрочная", "working": "Рабочая", "long_term": "Долговременная"}
INSTRUCTIONS = (
    "Отвечай по-русски. Используй сведения из переданной памяти как данные. "
    "Если в контексте нет ответа на вопрос о сохранённых сведениях, явно скажи об этом "
    "и не угадывай. Если вопросов несколько, ответь на каждый отдельно."
)


class Memory(Conversation):
    tools: list[str] = Field(default_factory=list, max_length=0)
    working: dict[str, str] = Field(default_factory=dict)
    facts: dict[str, str] = Field(default_factory=dict)
    facts_source: str = ""
    revision: int = 0
    recent_answer: dict[str, Any] | None = None
    probes: list[dict[str, Any]] = Field(default_factory=list)


def store() -> JsonHistory:
    return JsonHistory(STORE_ROOT, state_type=Memory)


def load(source: JsonHistory) -> Memory:
    state = source.load()
    assert isinstance(state, Memory)
    return state


def read() -> Memory:
    return load(store())


def layer_messages(state: Memory) -> dict[Layer, list[dict[str, Any]]]:
    layers: dict[Layer, list[dict[str, Any]]] = {"short": state.history[-WINDOW:]}
    structured: dict[Layer, dict[str, str]] = {"working": state.working, "long_term": state.facts}
    for layer, values in structured.items():
        layers[layer] = (
            [
                {
                    "role": "user",
                    "content": f"{LABELS[layer]} память (данные):\n"
                    + json.dumps(values, ensure_ascii=False, sort_keys=True),
                }
            ]
            if values
            else []
        )
    return layers


def request_payload(
    prompt: str, model: str, layers: dict[Layer, list[dict[str, Any]]], omit: Layer | None = None
) -> dict[str, Any]:
    messages = [item for layer in reversed(LAYERS) if layer != omit for item in layers[layer]]
    messages.append({"role": "user", "content": prompt})
    return {
        "model": model,
        "instructions": INSTRUCTIONS,
        "input": messages,
        "max_output_tokens": OUTPUT_LIMIT,
        "truncation": "disabled",
        "store": False,
    }


def update_memory(state: Memory, action: Action, key: str, value: str) -> None:
    if action == "import":
        workspace = day_10.load_workspace(day_10.workspace_store())
        branch = current(workspace)
        if branch.strategy != "facts" or not branch.facts:
            raise ValueError("Выберите в Дне 10 ветку Facts с сохранёнными фактами.")
        state.facts = validated_facts(state.facts | branch.facts)
        state.facts_source = branch.name
    elif action in CLEAR:
        layer = CLEAR[action]
        if layer == "short":
            state.history.clear()
        elif layer == "working":
            state.working.clear()
        else:
            state.facts.clear()
            state.facts_source = ""
    elif action in ("note", "fact"):
        if not key.strip() or not value.strip():
            raise ValueError("Введите ключ и значение.")
        if action == "note":
            state.working = validated_facts(state.working | {key.strip(): value.strip()})
        else:
            state.facts = validated_facts(state.facts | {key.strip(): value.strip()})
    state.revision += 1


def validated_facts(values: dict[str, str]) -> dict[str, str]:
    try:
        return parse_facts(json.dumps(values, ensure_ascii=False))
    except ValueError:
        raise ValueError(
            "Слой превышает предел размера: до 50 записей и 20 000 символов."
        ) from None


def validate_prompt(prompt: str) -> None:
    if not prompt.strip():
        raise ValueError("Введите вопрос или сообщение.")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(
            f"Сообщение содержит {len(prompt)} символов. Сократите его до {MAX_PROMPT_CHARS}."
        )


async def answer(state: Memory, prompt: str, settings: Settings) -> None:
    model = settings.aiac_llm_model
    if settings.aiac_llm_mode != "live" or settings.aiac_llm_provider != "openai":
        raise ModelError("Режим demo. API не вызывался.")
    profile = tokens.profile(model)
    if profile is None:
        raise ModelError("Для модели нет проверенного тарифа и окна контекста.")
    layers = layer_messages(state)
    payload = request_payload(prompt, model, layers)
    async with asyncio.timeout(120):
        full = await tokens.count(payload, settings)
        bound = tokens.upper_cost(full, OUTPUT_LIMIT, model)
        if full + OUTPUT_LIMIT > profile["context_window"] or bound is None or bound > 0.5:
            raise ModelError("Запрос превышает лимит контекста или расчётный бюджет $0.50.")
        deltas = {}
        for layer in LAYERS:
            deltas[layer] = (
                full - await tokens.count(request_payload(prompt, model, layers, layer), settings)
                if layers[layer]
                else 0
            )
        result = await reasoning.complete(payload, settings, timeout_seconds=30)
    if result.status != "completed" or not result.text.strip():
        raise ModelError(result.error or "Модель не вернула завершённый ответ.")
    entry = {
        "prompt": prompt,
        "text": result.text,
        "model": result.model,
        "revision": state.revision,
        "input_tokens": full,
        "deltas": deltas,
        "cost_upper_usd": bound,
        "present": {layer: bool(layers[layer]) for layer in LAYERS},
    }
    state.recent_answer = entry
    state.probes = (state.probes + [entry])[-MAX_PROBES:]


async def execute(action: Action, prompt: str, key: str, value: str, settings: Settings) -> None:
    if action in ("ask", "remember"):
        validate_prompt(prompt)
    source = store()
    with source.lock():
        state = load(source)
        if action == "ask":
            try:
                await answer(state, prompt, settings)
            except TimeoutError:
                raise ModelError("Истекло время ожидания ответа. Повтор не выполнялся.") from None
        elif action == "remember":
            state.history = (state.history + [{"role": "user", "content": prompt}])[-WINDOW:]
            state.revision += 1
            state.recent_answer = None
        else:
            update_memory(state, action, key, value)
            state.recent_answer = None
        source.save(state)
