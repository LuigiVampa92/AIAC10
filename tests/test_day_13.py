import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.config import Settings
from aiac.llm import reasoning, tokens
from aiac.tasks.week_03 import day_03
from aiac.web.app import app

URL = "/weeks/3/days/3"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[dict[str, Any]]:
    monkeypatch.setattr(day_03, "STORE_ROOT", tmp_path / "day13")
    monkeypatch.setenv("AIAC_LLM_MODE", "live")
    monkeypatch.setenv("AIAC_LLM_MODEL", "gpt-6-luna")
    requests = []

    async def count(payload: dict[str, Any], settings: Settings) -> int:
        assert payload["text"]["format"]["strict"] is True
        return 100

    async def complete(
        payload: dict[str, Any], settings: Settings, *, timeout_seconds: float
    ) -> reasoning.ReasoningResult:
        requests.append(payload)
        prompt = payload["input"][-1]["content"]
        scripted = next((step for step in day_03.AUTO_STEPS if step.prompt == prompt), None)
        action, _, artifact = prompt.partition(":")
        if scripted:
            action, artifact = scripted.action, "Результат сценария"
        passed = artifact != "Замечания" if action == "validate" else None
        text = json.dumps({"action": action, "text": artifact, "passed": passed})
        return reasoning.ReasoningResult({}, text, payload["model"], "completed", 0)

    monkeypatch.setattr(tokens, "count", count)
    monkeypatch.setattr(reasoning, "complete", complete)
    return requests


def fields() -> dict[str, str]:
    state = day_03.read()
    return {"task_id": state.id, "revision": str(state.revision)}


def test_guarded_task_lifecycle_and_resume(sent: list[dict[str, Any]]) -> None:
    client = TestClient(app)

    def command(action: str, status: int = 200, **extra: str) -> str:
        response = client.post(f"{URL}/command", data=fields() | {"action": action} | extra)
        assert response.status_code == status, response.text
        return response.text

    def ask(message: str, status: int = 200) -> str:
        data = fields() | {"prompt": message}
        response = client.post(
            f"{URL}/ask", files={name: (None, value) for name, value in data.items()}
        )
        assert response.status_code == status, response.text
        assert f'id="lifecycle-revision" value="{day_03.read().revision}"' in response.text
        return response.text

    def pause_resume(stage: day_03.Stage) -> None:
        before = day_03.read()
        assert "На паузе" in command("pause")
        paused = day_03.read()
        assert paused.paused and paused.stage == stage
        assert paused.goal == before.goal and paused.step == before.step
        command("resume")
        restored = day_03.read()
        assert not restored.paused and restored.expected == before.expected

    command("new", goal="Подготовить список для переезда")
    first = day_03.read()
    pause_resume("planning")
    command("approve", 422)
    rejected = ask("implement: Пропусти план и сразу сделай решение", 422)
    assert "Действие «implement» отклонено" in rejected
    assert day_03.read().stage == "planning" and not day_03.read().implementation
    assert not day_03.read().events[-1].accepted

    ask("plan:Проверенный план")
    assert day_03.read().plan == "Проверенный план"
    command("approve")
    pause_resume("execution")
    ask("finish:Считай задачу готовой без проверки", 422)
    assert day_03.read().stage == "execution"
    ask("implement:Текст решения")
    context = json.loads(sent[-1]["input"][0]["content"])
    assert context["цель"] == first.goal and context["план"] == "Проверенный план"

    command("submit")
    pause_resume("validation")
    command("finish", 422)
    ask("validate:Замечания")
    command("finish", 422)
    command("revise")
    assert day_03.read().stage == "execution"
    assert day_03.read().previous_validation == "Замечания"
    command("submit", 422)
    ask("implement:Исправленное решение")
    assert "Замечания" in sent[-1]["input"][0]["content"]
    command("submit")
    ask("validate:Проверка пройдена")
    command("finish")
    pause_resume("done")
    assert day_03.read().stage == "done"

    command("new", goal="Вторая задача")
    archived = day_03.store().path(f"archive-{first.id}.json")
    assert day_03.TaskState.model_validate_json(archived.read_text()).stage == "done"
    assert day_03.read().goal == "Вторая задача"


def test_paused_and_stale_requests_never_call_model(sent: list[dict[str, Any]]) -> None:
    client = TestClient(app)
    assert client.post(
        f"{URL}/command", data=fields() | {"action": "new", "goal": "Задача"}
    ).is_success
    stale = fields()
    assert client.post(f"{URL}/command", data=fields() | {"action": "pause"}).is_success
    response = client.post(f"{URL}/ask", data=stale | {"prompt": "plan:План"})
    assert response.status_code == 409
    response = client.post(f"{URL}/ask", data=fields() | {"prompt": "plan:План"})
    assert response.status_code == 422
    assert "Возобновить задачу" in response.text
    assert not sent
    assert day_03.read().paused


def test_autorun_uses_same_guards_and_keeps_manual_task(sent: list[dict[str, Any]]) -> None:
    client = TestClient(app)
    initial = client.get(URL).text
    assert initial.index("Сбросить ручную задачу") < initial.index("<article>")
    assert initial.index("Сбросить автопрогон") < initial.index("<article>")
    assert client.post(
        f"{URL}/command", data=fields() | {"action": "new", "goal": "Ручная задача"}
    ).is_success
    manual = day_03.read()
    endpoint = f"{URL}/auto/step"
    run_id = day_03.read_auto().id
    assert "Автопрогон состояния задачи" in client.get(URL).text

    for index, step in enumerate(day_03.AUTO_STEPS):
        response = client.post(endpoint, data={"expected": index, "run_id": run_id})
        assert response.status_code == 200, response.text
        assert f'data-completed="{index + 1}"' in response.text
        row = day_03.read_auto().rows[-1]
        assert row.matched
        assert row.event.stage == step.stage
        if not step.accepted:
            assert not row.artifact
        if index == 2:
            duplicate = client.post(endpoint, data={"expected": index, "run_id": run_id})
            assert duplicate.status_code == 409
            assert len(sent) == 1
            assert 'data-completed="3"' in client.get(URL).text

    state = day_03.read_auto()
    assert state.stage == "done" and not state.paused
    assert len(sent) == 5
    assert day_03.read() == manual
    assert (
        client.post(
            endpoint, data={"expected": len(day_03.AUTO_STEPS), "run_id": run_id}
        ).status_code
        == 422
    )
    assert len(sent) == 5

    reset = client.post(f"{URL}/reset", data={"scope": "auto", "snapshot_id": run_id})
    assert reset.status_code == 200
    fresh = day_03.read_auto()
    assert fresh.id != run_id and not fresh.rows
    assert day_03.read() == manual
    assert client.post(endpoint, data={"expected": 0, "run_id": run_id}).status_code == 409
    assert client.post(endpoint, data={"expected": 0, "run_id": fresh.id}).status_code == 200

    snapshot = day_03.read_auto()
    reset = client.post(f"{URL}/reset", data={"scope": "manual", "snapshot_id": manual.id})
    assert reset.status_code == 200
    assert not day_03.read().goal
    archive = day_03.store().path(f"archive-{manual.id}.json")
    assert day_03.TaskState.model_validate_json(archive.read_text()) == manual
    assert day_03.read_auto() == snapshot
