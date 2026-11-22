from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.agents.branches import current
from aiac.agents.storage import JsonHistory
from aiac.config import Settings
from aiac.llm.reasoning import ReasoningResult
from aiac.tasks.week_02 import day_05 as day_10
from aiac.tasks.week_03 import day_01 as day_11
from aiac.web.app import app

URL = "/weeks/3/days/1"


@pytest.fixture
def isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(day_11, "STORE_ROOT", tmp_path / "day11")
    monkeypatch.setattr(day_10, "STORE_ROOT", tmp_path / "day10")


def test_import_recall_and_cumulative_clear(
    monkeypatch: pytest.MonkeyPatch, isolated: None
) -> None:
    source: JsonHistory = day_10.workspace_store()
    workspace = day_10.load_workspace(source)
    branch = current(workspace)
    branch.strategy = "facts"
    branch.facts = {"Справочник": "Сапфир-319"}
    branch.history = [{"role": "user", "content": "Не переносить этот диалог"}]
    source.save(workspace)

    counts: list[list[dict[str, Any]]] = []
    requests: list[list[dict[str, Any]]] = []

    async def count(payload: dict[str, Any], settings: Settings) -> int:
        counts.append(payload["input"])
        return sum(len(item["content"]) for item in payload["input"])

    async def complete(
        payload: dict[str, Any], settings: Settings, *, timeout_seconds: float
    ) -> ReasoningResult:
        assert payload["store"] is False
        assert payload["max_output_tokens"] == 1024
        requests.append(payload["input"])
        return ReasoningResult({}, "Контрольный ответ", payload["model"], "completed", 0)

    monkeypatch.setattr(day_11.tokens, "count", count)
    monkeypatch.setattr(day_11.reasoning, "complete", complete)
    monkeypatch.setenv("AIAC_LLM_MODE", "live")
    monkeypatch.setenv("AIAC_LLM_MODEL", "gpt-6-luna")
    client = TestClient(app)

    def post(action: str, **fields: str) -> None:
        if action in ("ask", "remember"):
            response = client.post(
                f"{URL}/memory?dialog_action={action}",
                files={name: (None, value) for name, value in fields.items()},
            )
        else:
            response = client.post(f"{URL}/memory", data={"action": action, **fields})
        assert response.status_code == 200, response.text

    post("import")
    post("note", key="Код задачи", value="Мята-581")
    post("remember", prompt="Код диалога Клён-247.")
    assert day_11.read().history == [{"role": "user", "content": "Код диалога Клён-247."}]
    assert not counts and not requests

    expected = {"short": "Клён-247", "working": "Мята-581", "long_term": "Сапфир-319"}
    for removed in (None, "short", "working", "long_term"):
        if removed:
            post(f"clear_{removed}")
            expected.pop(removed)
        counts.clear()
        post("ask", prompt="Назови три кода.")
        entry = day_11.read().probes[-1]
        assert len(counts) == len(expected) + 1
        assert counts[0] == requests[-1]
        assert entry["present"] == {layer: layer in expected for layer in day_11.LAYERS}
        packed = str(requests[-1])
        assert packed.count("Назови три кода.") == 1
        assert "Не переносить этот диалог" not in packed
        assert "Контрольный ответ" not in packed
        for layer, token in {
            "short": "Клён-247",
            "working": "Мята-581",
            "long_term": "Сапфир-319",
        }.items():
            assert (token in packed) == (layer in expected)
            if layer in expected:
                variant = counts[1 + list(expected).index(layer)]
                assert token not in str(variant)
                assert entry["deltas"][layer] == entry["input_tokens"] - sum(
                    len(item["content"]) for item in variant
                )
            else:
                assert entry["deltas"][layer] == 0

    assert len(day_11.read().probes) == 4
    assert current(day_10.load_workspace(source)).facts == branch.facts
    assert "Контрольный ответ" in client.get(URL).text


def test_demo_allows_local_edits_but_blocks_generation(isolated: None) -> None:
    client = TestClient(app)
    assert (
        client.post(
            f"{URL}/memory", data={"action": "note", "key": "phase", "value": "draft"}
        ).status_code
        == 200
    )
    result = client.post(f"{URL}/memory", data={"action": "remember", "prompt": "Hello"})
    assert result.status_code == 200
    assert day_11.read().history == [{"role": "user", "content": "Hello"}]
    before = day_11.read()
    result = client.post(f"{URL}/memory", data={"action": "ask", "prompt": "Hello"})
    assert result.status_code == 503
    assert "API не вызывался" in result.text
    assert day_11.read() == before


def test_dialog_order_and_long_prompt_validation(isolated: None) -> None:
    client = TestClient(app)
    page = client.get(URL).text
    assert page.index("Диалог и контрольные вопросы") < page.index("Слои памяти")
    assert page.index("Журнал контрольных ответов") < page.index("Слои памяти")
    assert "data-async-task" in page
    assert "data-request-progress" in page
    assert page.index("dialog_action=remember") < page.index("dialog_action=ask")

    url = f"{URL}/memory"
    missing_action = client.post(url, files={"prompt": (None, "Вопрос")})
    assert missing_action.status_code == 422
    assert "Выберите действие." in missing_action.text
    assert missing_action.headers["content-type"].startswith("text/html")

    multiline = "строка\r\n" * (day_11.MAX_PROMPT_CHARS // len("строка\n"))
    response = client.post(f"{url}?dialog_action=ask", files={"prompt": (None, multiline)})
    assert response.status_code == 503
    assert "API не вызывался" in response.text

    prompt = "x" * day_11.MAX_PROMPT_CHARS + "<черновик>"
    response = client.post(url, data={"action": "ask", "prompt": prompt})
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("text/html")
    assert 'role="alert"' in response.text
    assert "Сократите его до 32000" in response.text
    assert "&lt;черновик&gt;</textarea>" in response.text
