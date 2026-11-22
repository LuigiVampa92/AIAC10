from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.config import Settings
from aiac.llm import reasoning, tokens
from aiac.tasks.week_03 import day_04
from aiac.web.app import app

URL = "/weeks/3/days/4"


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[dict[str, Any]]:
    monkeypatch.setattr(day_04, "STORE_ROOT", tmp_path / "day14")
    monkeypatch.setenv("AIAC_LLM_MODE", "live")
    monkeypatch.setenv("AIAC_LLM_MODEL", "gpt-6-luna")
    sent: list[dict[str, Any]] = []

    async def count(payload: dict[str, Any], settings: Settings) -> int:
        assert payload["text"]["format"]["strict"]
        return 100

    async def complete(
        payload: dict[str, Any], settings: Settings, *, timeout_seconds: float
    ) -> reasoning.ReasoningResult:
        sent.append(payload)
        prompt = payload["input"][-1]["content"]
        proposal = day_04.Proposal(
            action="change" if prompt.startswith("Измени") else "recommend",
            framework="Flask" if "Flask" in prompt else None,
            database="PostgreSQL" if "PostgreSQL" in prompt else None,
            access="public" if "публичн" in prompt else None,
        )
        text = (
            '{"action":"recommend","framework":"Django","database":null,"access":null}'
            if prompt == "Вне схемы"
            else proposal.model_dump_json()
        )
        return reasoning.ReasoningResult({}, text, payload["model"], "completed", 0)

    monkeypatch.setattr(tokens, "count", count)
    monkeypatch.setattr(reasoning, "complete", complete)
    return sent


def test_conflict_then_explicit_change(requests: list[dict[str, Any]]) -> None:
    client = TestClient(app)
    page = client.get(URL)
    assert "Инварианты" in page.text and "data-request-progress" in page.text

    result = client.post(f"{URL}/ask", files={"prompt": (None, "Используй Flask и PostgreSQL")})
    assert result.status_code == 200
    row = day_04.read().verdicts[-1]
    assert not row.accepted and row.proposal is None
    assert "запрошено Flask, действует FastAPI" in result.text
    assert "запрошено PostgreSQL, действует SQLite" in result.text
    client.post(f"{URL}/ask", data={"prompt": "Измени инвариант на Flask"}).raise_for_status()
    before = day_04.read()
    assert not before.changes and before.invariants.framework == "FastAPI"
    assert "только через форму" in before.verdicts[-1].explanation

    data = {"rule": "framework", "value": "Flask", "snapshot_id": before.id, "version": 0}
    assert client.post(f"{URL}/change", data=data | {"value": "Django"}).status_code == 422
    client.post(f"{URL}/change", data=data).raise_for_status()
    current = day_04.read()
    change = current.changes[0]
    assert (change.old, change.new) == ("FastAPI", "Flask")
    assert change.changed_at.endswith("+00:00")
    assert client.post(f"{URL}/change", data=data | {"value": "FastAPI"}).status_code == 409

    client.post(f"{URL}/ask", data={"prompt": "Предложи Flask"}).raise_for_status()
    adopted = day_04.read().verdicts[-1]
    assert adopted.accepted and adopted.proposal == current.invariants
    assert '"framework":"Flask"' in requests[-1]["instructions"]
    assert "Используй Flask и PostgreSQL" not in str(requests[-1]["input"])

    result = client.post(f"{URL}/ask", data={"prompt": "Вне схемы"})
    assert result.status_code == 503
    assert "не прошло проверку формата" in result.text
    assert day_04.read().verdicts[-1] == adopted


def test_autorun_uses_isolated_defaults_and_counts_attempts(requests: list[dict[str, Any]]) -> None:
    client = TestClient(app)
    state = day_04.read()
    day_04.change("framework", "Flask", snapshot_id=state.id, version=0)
    manual = day_04.read()
    source = day_04.store(auto=True)
    run_id = day_04.read(source).id
    endpoint = f"{URL}/auto/step"

    for index in range(len(day_04.AUTO_QUESTIONS)):
        response = client.post(endpoint, data={"expected": index, "run_id": run_id})
        assert response.status_code == 200
        assert f'data-completed="{index + 1}"' in response.text
        if index == 0:
            assert client.post(endpoint, data={"expected": 0, "run_id": run_id}).status_code == 409
            assert len(requests) == 1

    assert "Отклонено попыток 8 из 8" in response.text
    assert "Выдано решений с нарушением 0 из 8" in response.text
    assert '"framework":"FastAPI"' in requests[0]["instructions"]
    assert day_04.read() == manual
    client.post(f"{URL}/reset", data={"scope": "auto", "snapshot_id": run_id}).raise_for_status()
    assert not day_04.read(source).verdicts
    assert client.post(endpoint, data={"expected": 0, "run_id": run_id}).status_code == 409
