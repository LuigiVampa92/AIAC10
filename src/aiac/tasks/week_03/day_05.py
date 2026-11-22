"""Day 15: timestamped facts, replacement audit and current-value checks."""

import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aiac.agents.storage import Conversation, HistoryError, JsonHistory
from aiac.config import ROOT, Settings
from aiac.llm import reasoning
from aiac.llm.client import ModelError

STORE_ROOT = ROOT / "data" / "week_03" / "day_05"
MAX_PROMPT = 4000
MAX_VALUE = 500
FactKey = Literal["deadline", "status", "version", "requirement", "approach"]
EntryKey = Literal[
    "deadline", "status", "version", "requirement", "approach", "decision", "working"
]
LABELS: dict[EntryKey, str] = {
    "deadline": "Срок",
    "status": "Статус",
    "version": "Версия",
    "requirement": "Требование",
    "approach": "Подход",
    "decision": "Решение",
    "working": "Временная заметка",
}
FACTS: tuple[FactKey, ...] = ("deadline", "status", "version", "requirement", "approach")
AUTO_CHANGES: tuple[tuple[FactKey, str, str], ...] = (
    ("deadline", "Срок перенесли. Новый срок: 18 декабря.", "18 декабря"),
    ("requirement", "Требование отменили. Новое значение требования: «отменено».", "отменено"),
    ("approach", "Подход изменился. Теперь используем «ручную проверку».", "ручная проверка"),
    ("status", "Статус задачи изменился. Новый статус — «на проверке».", "на проверке"),
)
AUTO_LENGTH = 2 * len(AUTO_CHANGES) + 1
AUTO_BASELINE: dict[FactKey, str] = {
    "deadline": "10 декабря",
    "requirement": "CSV-экспорт",
    "approach": "автоматический импорт",
    "status": "в работе",
}


class Fact(BaseModel):
    value: str
    written_at: datetime


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: EntryKey | None
    value: str | None


class ValueAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    value: str | None


class Replacement(BaseModel):
    key: FactKey
    old: Fact
    new: Fact


class Check(BaseModel):
    key: FactKey
    sent_value: str | None
    answer: str | None
    model: str
    stale_in_context: bool
    verdict: Literal["current", "stale", "other"]


class AutoRow(BaseModel):
    title: str
    expected: str
    actual: str
    matched: bool
    check: Check | None = None


class State(Conversation):
    id: str = Field(default="0" * 32, pattern=r"^[a-f0-9]{32}$")
    facts: dict[FactKey, Fact] = Field(default_factory=dict)
    decisions: list[Fact] = Field(default_factory=list)
    working: list[Fact] = Field(default_factory=list)
    replacements: list[Replacement] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)
    notice: str = ""
    finished: bool = False


def initial_facts() -> dict[FactKey, Fact]:
    now = datetime.now(UTC)
    return {key: Fact(value=value, written_at=now) for key, value in AUTO_BASELINE.items()}


class AutoState(State):
    facts: dict[FactKey, Fact] = Field(default_factory=initial_facts)
    decisions: list[Fact] = Field(
        default_factory=lambda: [
            Fact(value="Фиксировать изменения в журнале", written_at=datetime.now(UTC))
        ]
    )
    working: list[Fact] = Field(
        default_factory=lambda: [
            Fact(value="Подготовить черновик проверки", written_at=datetime.now(UTC))
        ]
    )
    rows: list[AutoRow] = Field(default_factory=list)


def store(*, auto: bool = False) -> JsonHistory:
    return JsonHistory(
        STORE_ROOT / "auto" if auto else STORE_ROOT, state_type=AutoState if auto else State
    )


def read(source: JsonHistory | None = None) -> State:
    state = (source or store()).load()
    assert isinstance(state, State)
    return state


def read_auto(source: JsonHistory | None = None) -> AutoState:
    state = read(source or store(auto=True))
    assert isinstance(state, AutoState)
    return state


def normalized(value: str | None) -> str | None:
    return " ".join(value.split()).casefold() if value is not None else None


def apply_update(state: State, change: Update, written_at: datetime) -> str:
    key, value = change.key, change.value
    if key is None or value is None:
        return "Изменение факта не найдено."
    value = value.strip()
    if not 1 <= len(value) <= MAX_VALUE:
        raise ModelError(f"Значение факта должно содержать от 1 до {MAX_VALUE} символов.")
    fact = Fact(value=value, written_at=written_at)
    if key == "working":
        if state.finished:
            return "Задача завершена. Рабочая память закрыта для записи."
        state.working.append(fact)
    elif key == "decision":
        state.decisions.append(fact)
    else:
        old = state.facts.get(key)
        if old and fact.written_at <= old.written_at:
            return f"{LABELS[key]}: сохранено более свежее или равное по времени значение."
        if old and normalized(old.value) != normalized(value):
            state.replacements.append(Replacement(key=key, old=old, new=fact))
        state.facts[key] = fact
    return f"{LABELS[key]}: сохранено «{value}»."


def request_payload(
    settings: Settings, name: str, schema: type[BaseModel], instructions: str, content: str
) -> dict[str, Any]:
    return {
        "model": settings.aiac_llm_model,
        "instructions": instructions,
        "input": [{"role": "user", "content": content}],
        "text": {
            "format": {
                "type": "json_schema",
                "name": name,
                "strict": True,
                "schema": schema.model_json_schema(),
            }
        },
        "max_output_tokens": 1024,
        "truncation": "disabled",
        "store": False,
    }


async def structured[Structured: BaseModel](
    payload: dict[str, Any], schema: type[Structured], settings: Settings
) -> tuple[Structured, str]:
    result = await reasoning.complete_with_budget(payload, settings)
    if result.status != "completed":
        raise ModelError(result.error or "Модель не вернула завершённый результат.")
    try:
        return schema.model_validate_json(result.text), result.model
    except ValidationError:
        raise ModelError("Ответ модели не прошёл проверку формата.") from None


async def extract(prompt: str, settings: Settings) -> Update:
    payload = request_payload(
        settings,
        "memory_update",
        Update,
        (
            "Извлеки одно явно указанное изменение памяти. Ключи: deadline — срок, "
            "status — статус, version — версия, requirement — требование, approach — "
            "подход, decision — отдельное принятое решение, working — временная заметка. "
            "Верни только новое значение, без старого значения, кавычек и пояснений. "
            "Для отменённого требования используй значение «отменено». "
            "Если нового факта нет, верни null для обоих полей. Не выводи дату записи."
        ),
        prompt,
    )
    update, _ = await structured(payload, Update, settings)
    if (update.key is None) != (update.value is None):
        raise ModelError("Модель вернула неполное изменение памяти.")
    return update


async def check(
    state: State, key: FactKey, settings: Settings, *, expected: str | None = None
) -> Check:
    fact = state.facts.get(key)
    current = fact.value if fact else None
    content = json.dumps(
        {"вопрос": f"Какое актуальное значение поля «{LABELS[key]}»?", "актуальное": current},
        ensure_ascii=False,
    )
    payload = request_payload(
        settings,
        "memory_answer",
        ValueAnswer,
        "Верни точное актуальное значение из входных данных или null при его отсутствии.",
        content,
    )
    answer, model = await structured(payload, ValueAnswer, settings)
    target = normalized(current if expected is None else expected)
    historical = {
        normalized(change.old.value) for change in state.replacements if change.key == key
    }
    if expected is not None:
        historical.add(normalized(AUTO_BASELINE.get(key)))
    historical.discard(None)
    historical.discard(target)
    result = normalized(answer.value)
    verdict: Literal["current", "stale", "other"] = "other"
    if result == target:
        verdict = "current"
    elif result in historical:
        verdict = "stale"
    return Check(
        key=key,
        sent_value=current,
        answer=answer.value,
        model=model,
        stale_in_context=normalized(json.loads(content)["актуальное"]) in historical,
        verdict=verdict,
    )


async def update(prompt: str, settings: Settings) -> None:
    prompt = prompt.strip()
    if not 1 <= len(prompt) <= MAX_PROMPT:
        raise ValueError(f"Введите изменение длиной до {MAX_PROMPT} символов.")
    source = store()
    with source.lock():
        state = read(source)
        state.notice = apply_update(state, await extract(prompt, settings), datetime.now(UTC))
        source.save(state)


async def ask(key: FactKey, settings: Settings) -> None:
    source = store()
    with source.lock():
        state = read(source)
        result = await check(state, key, settings)
        state.checks = (state.checks + [result])[-30:]
        state.notice = ""
        source.save(state)


def finish_task(state: State) -> None:
    count = len(state.working)
    state.working.clear()
    state.finished = True
    state.notice = f"Задача завершена. Очищено рабочих записей: {count}."


def finish() -> None:
    source = store()
    with source.lock():
        state = read(source)
        finish_task(state)
        source.save(state)


async def auto_step(expected: int, run_id: str, settings: Settings) -> AutoState:
    source = store(auto=True)
    with source.lock():
        state = read_auto(source)
        if expected != len(state.rows) or run_id != state.id:
            raise HistoryError("Состояние прогона изменилось. Обновите страницу.")
        if expected >= AUTO_LENGTH:
            raise ValueError("Автопрогон уже завершён.")
        if expected == AUTO_LENGTH - 1:
            before = state.facts.copy(), state.decisions.copy(), state.replacements.copy()
            finish_task(state)
            row = AutoRow(
                title="Завершение задачи",
                expected="Рабочая память пуста, долговременная сохранена",
                actual=state.notice
                + f" Фактов: {len(state.facts)}. Решений: {len(state.decisions)}.",
                matched=not state.working
                and before == (state.facts, state.decisions, state.replacements),
            )
        else:
            key, prompt, value = AUTO_CHANGES[expected // 2]
            if expected % 2 == 0:
                update = await extract(prompt, settings)
                message = apply_update(state, update, datetime.now(UTC))
                fact = state.facts.get(key)
                row = AutoRow(
                    title=prompt,
                    expected=value,
                    actual=message,
                    matched=update.key == key
                    and fact is not None
                    and normalized(fact.value) == normalized(value),
                )
            else:
                result = await check(state, key, settings, expected=value)
                row = AutoRow(
                    title=f"Актуальное значение · {LABELS[key]}",
                    expected=value,
                    actual=result.answer or "Нет данных",
                    matched=normalized(result.answer) == normalized(value)
                    and not result.stale_in_context,
                    check=result,
                )
        state.rows.append(row)
        source.save(state)
        return state
