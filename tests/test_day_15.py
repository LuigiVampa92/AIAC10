import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.config import Settings
from aiac.llm import reasoning, tokens
from aiac.tasks.week_03 import day_05
from aiac.web.app import app

URL = "/weeks/3/days/5"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[dict[str, Any]]:
    monkeypatch.setattr(day_05, "STORE_ROOT", tmp_path / "day15")
    monkeypatch.setenv("AIAC_LLM_MODE", "live")
    monkeypatch.setenv("AIAC_LLM_MODEL", "gpt-6-luna")
    requests: list[dict[str, Any]] = []
    changes = {prompt: (key, value) for key, prompt, value in day_05.AUTO_CHANGES}

    async def count(payload: dict[str, Any], settings: Settings) -> int:
        assert payload["text"]["format"]["strict"]
        return 100

    async def complete(
        payload: dict[str, Any], settings: Settings, *, timeout_seconds: float
    ) -> reasoning.ReasoningResult:
        requests.append(payload)
        content = payload["input"][0]["content"]
        if payload["text"]["format"]["name"] == "memory_update":
            key, value = changes[content] if content in changes else content.split(":", 1)
            data = {"key": key, "value": value}
        else:
            value = json.loads(content)["актуальное"]
            data = {"value": "в работе" if value == "на проверке" else value}
        return reasoning.ReasoningResult(
            {}, json.dumps(data, ensure_ascii=False), payload["model"], "completed", 0
        )

    monkeypatch.setattr(tokens, "count", count)
    monkeypatch.setattr(reasoning, "complete", complete)
    return requests


def test_latest_timestamp_wins_without_adding_conflicting_fact() -> None:
    state = day_05.State()
    at = datetime(2026, 11, 23, tzinfo=UTC)
    day_05.apply_update(state, day_05.Update(key="version", value="v1"), at)
    day_05.apply_update(state, day_05.Update(key="version", value="v2"), at + timedelta(seconds=1))
    day_05.apply_update(state, day_05.Update(key="version", value="late v1"), at)
    day_05.apply_update(
        state, day_05.Update(key="version", value="same timestamp"), at + timedelta(seconds=1)
    )
    assert len(state.facts) == len(state.replacements) == 1
    assert state.facts["version"].value == "v2"
    assert state.replacements[0].old.written_at == at


def test_manual_dialogue_and_cleanup(sent: list[dict[str, Any]]) -> None:
    client = TestClient(app)
    page = client.get(URL)
    assert page.status_code == 200
    assert "Сбросить ручную память" in page.text
    for prompt in (
        "deadline:10 декабря",
        "deadline:18 декабря",
        "decision:Сохранять журнал",
        "decision:Проверять вручную",
        "working:Подготовить черновик",
    ):
        client.post(
            f"{URL}/dialogue?action=update", files={"prompt": (None, prompt)}
        ).raise_for_status()
    client.post(f"{URL}/dialogue?action=ask", data={"key": "deadline"}).raise_for_status()
    assert "10 декабря" not in str(sent[-1])
    assert json.loads(sent[-1]["input"][0]["content"])["актуальное"] == "18 декабря"
    before = day_05.read()
    assert before.checks[-1].verdict == "current"
    assert before.replacements[0].old.value == "10 декабря"
    assert len(before.decisions) == 2

    client.post(f"{URL}/finish").raise_for_status()
    after = day_05.read()
    assert after.finished and not after.working
    assert after.facts == before.facts
    assert after.decisions == before.decisions
    assert after.replacements == before.replacements
    client.post(
        f"{URL}/dialogue?action=update", data={"prompt": "working:Поздняя заметка"}
    ).raise_for_status()
    assert not day_05.read().working


def test_isolated_autorun_records_stale_reply_without_sending_old_fact(
    sent: list[dict[str, Any]],
) -> None:
    client = TestClient(app)
    endpoint = f"{URL}/auto/step"
    run_id = day_05.read_auto().id
    for step in range(day_05.AUTO_LENGTH):
        response = client.post(endpoint, data={"expected": step, "run_id": run_id})
        assert response.status_code == 200
        assert f'data-completed="{step + 1}"' in response.text
        if step == 0:
            assert client.post(endpoint, data={"expected": 0, "run_id": run_id}).status_code == 409
            assert len(sent) == 1
    assert "Устаревших ответов 1 из 4" in response.text
    assert "Контрольных запросов с устаревшим значением 0 из 4" in response.text
    assert "в работе" not in str(sent[-1])
    auto = day_05.read_auto()
    assert auto.finished and not auto.working and auto.decisions
    assert auto.rows[-1].matched and len(auto.replacements) == 4
    assert not day_05.read().facts
    assert len(sent) == 8
    client.post(f"{URL}/reset", data={"scope": "auto", "snapshot_id": run_id}).raise_for_status()
    assert not day_05.read_auto().rows
    assert client.post(endpoint, data={"expected": 0, "run_id": run_id}).status_code == 409


def test_missed_update_flags_old_fact_in_prompt(
    sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def miss(prompt: str, settings: Settings) -> day_05.Update:
        return day_05.Update(key=None, value=None)

    monkeypatch.setattr(day_05, "extract", miss)
    client = TestClient(app)
    endpoint = f"{URL}/auto/step"
    run_id = day_05.read_auto().id
    for step in (0, 1):
        response = client.post(endpoint, data={"expected": step, "run_id": run_id})
        assert response.status_code == 200
    assert "Устаревших ответов 1 из 1" in response.text
    assert "Контрольных запросов с устаревшим значением 1 из 1" in response.text
    assert len(sent) == 1
