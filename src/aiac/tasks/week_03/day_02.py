"""Day 12: isolated profiles, dialogue updates and manual evaluation."""

import asyncio
import re
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aiac.agents.storage import Conversation, JsonHistory
from aiac.config import ROOT, Settings
from aiac.llm import reasoning, tokens
from aiac.llm.client import ModelError
from aiac.tasks.week_03 import day_01 as memory

STORE_ROOT = ROOT / "data" / "week_03" / "day_02"
SERIES_LENGTH = 10
AUTO_QUESTIONS = (
    "Как отсортировать список чисел в Python по возрастанию?",
    "Как удалить дубликаты из списка в Python, сохранив порядок?",
    "Как проверить, что список в Python содержит нужное значение?",
    "Как объединить два списка в Python?",
    "Как посчитать частоту каждого слова в списке Python?",
    "Как отсортировать словарь Python по значениям?",
    "Как разбить строку Python на слова?",
    "Как оставить в списке Python только чётные числа?",
    "Как прочитать JSON из строки в Python?",
    "Как обработать ошибку преобразования строки в целое число в Python?",
)
MAX_QUESTION = 4000
MAX_COMPARISONS = 20
OUTPUT_LIMIT = 2048

ProfileId = Literal["brief", "detailed"]
Mode = Literal["dialogue", "comparison", "series"]
Length = Literal["brief", "detailed"]
Code = Literal["with", "without"]
Tone = Literal["formal", "informal"]
LABELS: dict[ProfileId, str] = {"brief": "Краткий", "detailed": "Подробный"}


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    length: Length
    code: Code
    tone: Tone
    constraints: str = Field(default="", max_length=500)


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: str
    length: Length | None
    code: Code | None
    tone: Tone | None
    constraints: str | None


class Observation(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    question: str
    answer: str
    model: str
    preferences: Preferences
    grade: bool | None = None

    @property
    def signals(self) -> dict[str, str | int]:
        prose, blocks = re.subn(r"```[^\n]*\n.*?```|~~~[^\n]*\n.*?~~~", "", self.answer, flags=re.S)
        prose = re.sub(r"`[^`\n]+`", "", prose).strip()
        formal = re.search(r"\b(?:вы|вам|вас|ваш\w*)\b", prose, re.I)
        informal = re.search(r"\b(?:ты|тебе|тебя|твой|твоя|твои|твоё)\b", prose, re.I)
        address = (
            "Смешанное"
            if formal and informal
            else "Вы"
            if formal
            else "Ты"
            if informal
            else "Нет явного"
        )
        return {
            "sentences": sum(bool(part.strip()) for part in re.split(r"[.!?]+(?=\s|$)", prose)),
            "code": "Есть" if blocks else "Нет",
            "address": address,
        }


class Profile(memory.Memory):
    preferences: Preferences
    series: list[Observation] = Field(default_factory=list)
    auto_series: list[Observation] = Field(default_factory=list)


def default_profiles() -> dict[ProfileId, Profile]:
    return {
        "brief": Profile(preferences=Preferences(length="brief", code="without", tone="formal")),
        "detailed": Profile(
            preferences=Preferences(length="detailed", code="with", tone="informal")
        ),
    }


class Workspace(Conversation):
    profiles: dict[ProfileId, Profile] = Field(default_factory=default_profiles)
    comparisons: dict[str, dict[ProfileId, Observation]] = Field(default_factory=dict)
    latest: Observation | None = None


def store() -> JsonHistory:
    return JsonHistory(STORE_ROOT, state_type=Workspace)


def read(source: JsonHistory | None = None) -> Workspace:
    state = (source or store()).load()
    assert isinstance(state, Workspace)
    return state


def instructions(prefs: Preferences, mode: Mode) -> str:
    rule = (
        "Меняй профиль только при явно высказанном устойчивом предпочтении пользователя "
        "в последнем сообщении. Разовая просьба действует только на текущий ответ. "
        "Для неизменённых полей верни null. Для constraints верни полный новый текст "
        "ограничений до 500 символов либо пустую строку для явной отмены. "
        "Учти новые предпочтения уже в этом ответе."
        if mode == "dialogue"
        else "Режим проверки: соблюдай зафиксированные предпочтения. "
        "Верни null во всех полях обновления."
    )
    return (
        "Ты персонализированный ассистент. Ответь по-русски в поле answer. "
        "brief означает до трёх предложений основного текста; detailed означает "
        "развёрнутое объяснение минимум с двумя содержательными пунктами. "
        "with означает пример кода в Markdown, когда тема допускает код. "
        "without означает без кода. "
        "formal означает обращение на «вы», informal — обращение на «ты». "
        f"Текущие предпочтения (JSON): {prefs.model_dump_json()}. {rule}"
    )


def messages(observation: Observation) -> list[dict[str, str]]:
    return [
        {"role": "user", "content": observation.question},
        {"role": "assistant", "content": observation.answer},
    ]


async def generate(
    profile: Profile,
    question: str,
    mode: Mode,
    settings: Settings,
    *,
    series: list[Observation] | None = None,
) -> tuple[Observation, Preferences]:
    model = settings.aiac_llm_model
    if settings.aiac_llm_mode != "live" or settings.aiac_llm_provider != "openai":
        raise ModelError("Режим demo. API не вызывался.")
    price_profile = tokens.profile(model)
    if price_profile is None:
        raise ModelError("Для модели нет проверенного тарифа и окна контекста.")

    prefs = profile.preferences
    layers = memory.layer_messages(profile)
    if mode == "comparison":
        layers = {layer: [] for layer in memory.LAYERS}
    elif mode == "series":
        turns = profile.series if series is None else series
        if len(turns) >= SERIES_LENGTH:
            raise ValueError("В серии уже десять ответов.")
        if turns:
            prefs = turns[0].preferences
        layers["short"] = [
            item for turn in turns[-(memory.WINDOW // 2) :] for item in messages(turn)
        ]
    payload = memory.request_payload(question, model, layers)
    payload.update(
        instructions=instructions(prefs, mode),
        max_output_tokens=OUTPUT_LIMIT,
        text={
            "format": {
                "type": "json_schema",
                "name": "personalized_answer",
                "strict": True,
                "schema": Reply.model_json_schema(),
            }
        },
    )
    try:
        async with asyncio.timeout(65):
            full = await tokens.count(payload, settings)
            bound = tokens.upper_cost(full, OUTPUT_LIMIT, model)
            if (
                full + OUTPUT_LIMIT > price_profile["context_window"]
                or bound is None
                or bound > 0.5
            ):
                raise ModelError("Запрос превышает лимит контекста или расчётный бюджет $0.50.")
            result = await reasoning.complete(payload, settings, timeout_seconds=30)
    except TimeoutError:
        raise ModelError("Истекло время ожидания. Повтор не выполнялся.") from None
    if result.status != "completed":
        raise ModelError(result.error or "Модель не вернула завершённый ответ.")
    try:
        reply = Reply.model_validate_json(result.text)
        updates = (
            reply.model_dump(exclude={"answer"}, exclude_none=True) if mode == "dialogue" else {}
        )
        updated = Preferences.model_validate(prefs.model_dump() | updates)
        if not reply.answer.strip():
            raise ValueError
    except (ValidationError, ValueError):
        raise ModelError("Модель вернула некорректный ответ. Изменения не сохранены.") from None
    return Observation(
        question=question, answer=reply.answer, model=result.model, preferences=updated
    ), updated


async def ask(profile_id: ProfileId, mode: Mode, question: str, settings: Settings) -> None:
    question = question.strip()
    if not 1 <= len(question) <= MAX_QUESTION:
        raise ValueError(f"Введите сообщение длиной от 1 до {MAX_QUESTION} символов.")
    source = store()
    with source.lock():
        state = read(source)
        profile = state.profiles[profile_id]
        observation, updated = await generate(profile, question, mode, settings)
        state.latest = observation
        if mode == "dialogue":
            profile.preferences = updated
            profile.history = (profile.history + messages(observation))[-memory.WINDOW :]
        elif mode == "series":
            profile.series.append(observation)
        else:
            group = state.comparisons.pop(question, {})
            group[profile_id] = observation
            state.comparisons[question] = group
            if len(state.comparisons) > MAX_COMPARISONS:
                del state.comparisons[next(iter(state.comparisons))]
        source.save(state)


async def auto_step(profile_id: ProfileId, expected: int, settings: Settings) -> Profile:
    source = store()
    with source.lock():
        state = read(source)
        profile = state.profiles[profile_id]
        rows = profile.auto_series
        if len(rows) != expected:
            raise ValueError("Состояние прогона изменилось. Обновите страницу перед продолжением.")
        if len(rows) >= len(AUTO_QUESTIONS):
            raise ValueError("Автопрогон уже завершён.")
        question = AUTO_QUESTIONS[expected] + " Обращайся ко мне напрямую."
        row, _ = await generate(profile, question, "series", settings, series=rows)
        rows.append(row)
        source.save(state)
        return profile


def grade(profile_id: ProfileId, observation_id: str, mark: bool) -> None:
    source = store()
    with source.lock():
        state = read(source)
        profile = state.profiles[profile_id]
        rows = (
            profile.series
            + profile.auto_series
            + [group[profile_id] for group in state.comparisons.values() if profile_id in group]
        )
        observation = next((row for row in rows if row.id == observation_id), None)
        if observation is None:
            raise ValueError("Ответ для оценки не найден.")
        observation.grade = mark
        source.save(state)


def update_profile(profile_id: ProfileId, prefs: Preferences) -> None:
    source = store()
    with source.lock():
        state = read(source)
        state.profiles[profile_id].preferences = prefs
        source.save(state)
