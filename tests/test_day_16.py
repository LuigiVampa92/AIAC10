import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.config import Settings
from aiac.llm import reasoning
from aiac.tasks.week_04 import day_01
from aiac.web import app as web


def test_day_16_missing_server(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(web, "Settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(day_01, "SERVER", tmp_path / "missing.js")
    with TestClient(web.app) as client:
        page = client.post("/weeks/4/days/1", data={"prompt": "probe", "mcp_action": "probe"})
    assert page.status_code == 503
    assert "Установите Filesystem MCP" in page.text


@pytest.mark.parametrize("action", ["probe", "external", "mixed"])
def test_day_16_filesystem_and_agent(monkeypatch, action: day_01.Action) -> None:
    if not day_01.SERVER.is_file():
        pytest.skip("Filesystem MCP is not installed in .cache/day16")
    settings = Settings(
        _env_file=None,
        aiac_llm_mode="live",
        aiac_llm_model="test-model",
        openai_api_key="test-key",
    )
    monkeypatch.setattr(web, "Settings", lambda: settings)
    requests: list[dict[str, Any]] = []
    expected_tools = {"read_text_file"}
    if action == "mixed":
        expected_tools.add("fixed_exchange")

    async def complete(
        payload: dict[str, Any], settings: Settings, *, timeout_seconds: float
    ) -> reasoning.ReasoningResult:
        requests.append(payload)
        assert {tool["name"] for tool in payload["tools"]} == expected_tools
        if len(requests) == 1:
            return tool_call("read_text_file", {"path": "order.txt"})
        previous = payload["input"][-1]
        assert previous["type"] == "function_call_output"
        if len(requests) == 2:
            assert previous["call_id"] == "call_read_text_file"
            assert "37.40 USD" in json.loads(previous["output"])["content"][0]
            if action == "mixed":
                return tool_call(
                    "fixed_exchange", {"amount": 37.4, "source": "USD", "target": "RUB"}
                )
        else:
            assert previous["call_id"] == "call_fixed_exchange"
            assert json.loads(previous["output"])["result"]["amount"] == "3366.00"
        return reasoning.ReasoningResult({}, "Готово", "test-model", "completed", 0)

    monkeypatch.setattr(reasoning, "complete", complete)
    with TestClient(web.app) as client:
        assert "День 16" in client.get("/weeks/4/days/1").text
        page = client.post("/weeks/4/days/1", data={"prompt": "Тест", "mcp_action": action})
    assert page.status_code == 200, page.text
    assert "Соединение установлено" in page.text
    assert "<code>read_text_file</code>" in page.text
    assert "<code>write_file</code>" not in page.text
    assert "test-key" not in page.text
    assert len(requests) == {"probe": 0, "external": 2, "mixed": 3}[action]
    if action != "probe":
        assert "тело запроса к модели" in page.text
        assert "Готово" in page.text


def tool_call(name: str, arguments: dict[str, Any]) -> reasoning.ReasoningResult:
    return reasoning.ReasoningResult(
        {
            "output": [
                {
                    "type": "function_call",
                    "name": name,
                    "arguments": json.dumps(arguments),
                    "call_id": f"call_{name}",
                }
            ]
        },
        "",
        "test-model",
        "completed",
        0,
    )
