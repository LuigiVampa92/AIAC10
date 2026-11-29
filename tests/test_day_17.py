import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.config import Settings
from aiac.llm import reasoning
from aiac.web import app as web

LOOKUP = "/weeks/4/days/2/lookup"


@pytest.mark.parametrize(
    ("order_id", "expected"),
    [(1648, "37.40 USD"), (999999, "Заказ № 999999 не найден.")],
)
def test_day_17_direct_mcp(monkeypatch, order_id: int, expected: str) -> None:
    monkeypatch.setattr(web, "Settings", lambda: Settings(_env_file=None))

    async def unexpected_model_call(*args: object, **kwargs: object) -> None:
        pytest.fail("The direct MCP lookup must not call a model")

    monkeypatch.setattr(reasoning, "complete", unexpected_model_call)
    with TestClient(web.app) as client:
        page = client.post(LOOKUP, data={"action": "direct", "order_id": order_id})
        invalid = client.post(LOOKUP, data={"action": "direct", "order_id": 0})
    assert page.status_code == 200
    assert expected in page.text
    assert "Схема get_order" in page.text
    assert invalid.status_code == 422


@pytest.mark.parametrize(
    ("order_id", "expected"),
    [
        (1721, {"order_id": 1721, "amount": "58.90", "currency": "EUR"}),
        (999999, {"error": "order_not_found", "message": "Заказ № 999999 не найден."}),
    ],
)
def test_day_17_agent_uses_mcp(monkeypatch, order_id: int, expected: dict[str, Any]) -> None:
    settings = Settings(
        _env_file=None, aiac_llm_mode="live", aiac_llm_model="test-model", openai_api_key="test-key"
    )
    monkeypatch.setattr(web, "Settings", lambda: settings)
    requests: list[dict[str, Any]] = []

    async def complete(
        payload: dict[str, Any], settings: Settings, *, timeout_seconds: float
    ) -> reasoning.ReasoningResult:
        requests.append(payload)
        if len(requests) == 1:
            (tool,) = payload["tools"]
            assert tool["name"] == "get_order"
            assert tool["parameters"]["required"] == ["order_id"]
            assert tool["parameters"]["properties"]["order_id"]["type"] == "integer"
            assert str(order_id) in payload["input"][-1]["content"]
            return reasoning.ReasoningResult(
                {
                    "output": [
                        {
                            "type": "function_call",
                            "name": "get_order",
                            "arguments": json.dumps({"order_id": order_id}),
                            "call_id": "call_order",
                        }
                    ]
                },
                "",
                "test-model",
                "completed",
                0,
            )
        output = payload["input"][-1]
        assert output["type"] == "function_call_output"
        assert output["call_id"] == "call_order"
        assert json.loads(output["output"]) == expected
        return reasoning.ReasoningResult({}, "Данные получены.", "test-model", "completed", 0)

    monkeypatch.setattr(reasoning, "complete", complete)
    with TestClient(web.app) as client:
        page = client.post(LOOKUP, data={"action": "agent", "order_id": order_id})
    assert page.status_code == 200
    assert len(requests) == 2
    assert "Данные получены." in page.text
    assert "get_order · MCP" in page.text
    assert "test-key" not in page.text
