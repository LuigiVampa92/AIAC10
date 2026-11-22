import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.config import Settings
from aiac.llm import tokens
from aiac.llm.reasoning import ReasoningResult
from aiac.tasks.week_03 import day_02 as day_12
from aiac.web.app import app

URL = "/weeks/3/days/2"


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[dict[str, Any]]:
    monkeypatch.setattr(day_12, "STORE_ROOT", tmp_path / "day12")
    monkeypatch.setenv("AIAC_LLM_MODE", "live")
    monkeypatch.setenv("AIAC_LLM_MODEL", "gpt-6-luna")
    sent: list[dict[str, Any]] = []

    async def count(payload: dict[str, Any], settings: Settings) -> int:
        assert payload["text"]["format"]["strict"] is True
        return 100

    async def complete(
        payload: dict[str, Any], settings: Settings, *, timeout_seconds: float
    ) -> ReasoningResult:
        sent.append(payload)
        prompt = payload["input"][-1]["content"]
        if prompt == "Повреждённый ответ":
            return ReasoningResult({}, "invalid JSON", payload["model"], "completed", 0)
        answer = {
            "answer": "Ответ для проверки",
            "length": None,
            "code": None,
            "tone": "informal" if prompt == "Всегда обращайся ко мне на ты" else None,
            "constraints": None,
        }
        return ReasoningResult(
            {}, json.dumps(answer, ensure_ascii=False), payload["model"], "completed", 0
        )

    monkeypatch.setattr(tokens, "count", count)
    monkeypatch.setattr(day_12.reasoning, "complete", complete)
    return sent


def ask(client: TestClient, profile: str, mode: str, prompt: str, status: int = 200) -> str:
    response = client.post(
        f"{URL}/ask", data={"profile_id": profile, "mode": mode, "prompt": prompt}
    )
    assert response.status_code == status, response.text
    return response.text


def test_dialogue_updates_profile_and_isolates_history(setup: list[dict[str, Any]]) -> None:
    client = TestClient(app)
    initial = client.get(URL).text
    assert initial.index("Сбросить данные Дня 12") < initial.index("<article>")
    assert "data-async-task" in initial
    assert "data-request-progress" in initial
    ask(client, "brief", "dialogue", "Всегда обращайся ко мне на ты")
    snapshot = day_12.read()
    assert snapshot.profiles["brief"].preferences.tone == "informal"
    assert snapshot.profiles["detailed"].history == []
    ask(client, "brief", "dialogue", "Следующий вопрос")
    assert '"tone":"informal"' in setup[-1]["instructions"]
    assert "Всегда обращайся" in str(setup[-1]["input"])
    ask(client, "detailed", "dialogue", "Независимый вопрос")
    assert "Всегда обращайся" not in str(setup[-1]["input"])
    assert '"length":"detailed"' in setup[-1]["instructions"]
    before = day_12.read()
    error = ask(client, "brief", "dialogue", "Повреждённый ответ", 503)
    assert "Изменения не сохранены" in error
    assert day_12.read() == before


def test_comparison_and_ten_turn_series(setup: list[dict[str, Any]]) -> None:
    client = TestClient(app)
    question = "Как отсортировать список в Python?"
    ask(client, "brief", "dialogue", "Сообщение только для диалога")
    ask(client, "brief", "comparison", question)
    ask(client, "detailed", "comparison", question)
    assert setup[-2]["input"] == setup[-1]["input"]
    assert '"tone":"formal"' in setup[-2]["instructions"]
    assert '"tone":"informal"' in setup[-1]["instructions"]
    assert '"code":"without"' in setup[-2]["instructions"]
    assert '"code":"with"' in setup[-1]["instructions"]

    def grade(profile_id: str, observation: day_12.Observation, passed: bool) -> str:
        response = client.post(
            f"{URL}/grade",
            data={
                "profile_id": profile_id,
                "observation_id": observation.id,
                "mark": str(passed).lower(),
            },
        )
        assert response.status_code == 200, response.text
        return response.text

    rows = day_12.read().comparisons[question]
    grade("brief", rows["brief"], True)
    assert "Соблюдено 1 из 2" in grade("detailed", rows["detailed"], False)

    ask(client, "brief", "series", "Вопрос 1")
    changed = client.post(
        f"{URL}/preferences",
        data={"profile_id": "brief", "length": "brief", "code": "without", "tone": "informal"},
    )
    assert changed.status_code == 200
    for index in range(2, 11):
        ask(client, "brief", "series", f"Вопрос {index}")
    assert "Вопрос 9" in str(setup[-1]["input"])
    assert "Сообщение только для диалога" not in str(setup[-1]["input"])
    series = day_12.read().profiles["brief"].series
    assert len(series) == 10
    assert all(row.preferences.tone == "formal" for row in series)
    assert "Оцените предыдущие ответы" in grade("brief", series[1], False)
    assert "Первое нарушение — ответ №2" in grade("brief", series[0], True)
    before = len(setup)
    assert "В серии уже десять ответов" in ask(client, "brief", "series", "Вопрос 11", 422)
    assert len(setup) == before


def test_auto_series_persists_steps_and_leaves_manual_series_empty(
    setup: list[dict[str, Any]],
) -> None:
    client = TestClient(app)
    endpoint = f"{URL}/auto/brief/step"
    run_id = day_12.read().id

    def step_request(expected: int):
        return client.post(endpoint, data={"expected": expected, "run_id": run_id})

    page = client.get(URL)
    assert "Автопрогон устойчивости" in page.text
    step = step_request(0)
    assert step.status_code == 200
    assert 'data-completed="1"' in step.text
    assert "Блок кода" in step.text
    assert day_12.AUTO_QUESTIONS[0] in step.text
    assert "Ответ для проверки" in step.text
    assert step_request(0).status_code == 422
    assert len(setup) == 1
    assert 'data-completed="1"' in client.get(URL).text

    for expected in range(1, 10):
        step = step_request(expected)
        assert step.status_code == 200
    assert 'data-completed="10"' in step.text
    assert day_12.AUTO_QUESTIONS[8] in str(setup[-1]["input"])
    assert day_12.AUTO_QUESTIONS[0] not in str(setup[-1]["input"])
    assert step_request(10).status_code == 422
    assert len(setup) == 10

    snapshot = day_12.read()
    assert not snapshot.profiles["brief"].series
    assert not snapshot.profiles["brief"].history
    assert not snapshot.profiles["detailed"].auto_series
    first = snapshot.profiles["brief"].auto_series[0]
    mark = client.post(
        f"{URL}/grade",
        data={"profile_id": "brief", "observation_id": first.id, "mark": "false"},
    )
    assert mark.status_code == 200
    assert "Первое нарушение — ответ №1." in mark.text

    sample = first.model_copy(
        update={"answer": "Вы можете так. Вот пример!\n```python\nprint(1)\n```"}
    )
    assert sample.signals == {"sentences": 2, "code": "Есть", "address": "Вы"}

    reset = client.post(f"{URL}/reset", data={"scope": "all", "snapshot_id": run_id})
    assert reset.status_code == 200
    fresh = day_12.read()
    assert fresh.id != run_id
    assert not fresh.profiles["brief"].auto_series and not fresh.comparisons
    archive = day_12.store().path(f"archive-{run_id}.json")
    assert (
        len(day_12.Workspace.model_validate_json(archive.read_text()).profiles["brief"].auto_series)
        == 10
    )
    assert step_request(0).status_code == 409
    assert len(setup) == 10
    assert client.post(endpoint, data={"expected": 0, "run_id": fresh.id}).status_code == 200
