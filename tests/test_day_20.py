import asyncio
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.agents.mcp_router import connect
from aiac.config import ROOT, Settings
from aiac.llm import reasoning
from aiac.tasks.week_04 import day_05 as task
from aiac.web import app as web

URL = "/weeks/4/days/5/orchestrate"


@pytest.fixture
def report_directory(monkeypatch):
    if not task.SERVER.is_file():
        pytest.skip("Install the Filesystem MCP server as documented for Day 16.")
    cache = ROOT / ".cache/tests"
    cache.mkdir(parents=True, exist_ok=True)
    execute = task.execute
    with TemporaryDirectory(dir=cache) as temporary:
        directory = Path(temporary)

        async def isolated(scenario: task.Scenario, *, settings: Settings | None = None):
            return await execute(scenario, directory=directory, settings=settings)

        monkeypatch.setattr(task, "execute", isolated)
        monkeypatch.setattr(web, "Settings", lambda: Settings(_env_file=None))
        yield directory


@pytest.mark.parametrize("scenario", ["normal", "reports_offline"])
def test_day_20_workflow(report_directory, scenario: task.Scenario) -> None:
    with TestClient(web.app) as client:
        page = client.post(URL, data={"scenario": scenario})
    assert page.status_code == 200
    assert "Заказ № 1648 · 37.40 USD" in page.text
    expected = task.FLOW if scenario == "normal" else task.FLOW[:2]
    assert tuple(re.findall(r"<summary>\d+\. (\w+)</summary>", page.text)) == expected
    files = list(report_directory.glob("report-*.json"))
    if scenario == "normal":
        (saved,) = files
        assert saved.name in page.text
        assert "files__list_directory" in page.text
        assert "reports__list_directory" in page.text
        assert page.text.count("соединение установлено · сессия завершена") == 3
        assert json.loads(saved.read_text()) == {"order_count": 1, "totals": {"USD": "37.40"}}
    else:
        assert "Отчёт не сохранён." in page.text
        assert "reports</code> · недоступен" in page.text
        assert page.text.count("соединение установлено · сессия завершена") == 2
        assert not files


def test_day_20_same_original_name_reaches_each_server(report_directory) -> None:
    async def run() -> None:
        async with connect(task.server_specs("normal", report_directory)) as router:
            await router.call(
                task.SAVE,
                {
                    "report": {"order_count": 1, "totals": {"USD": "37.40"}},
                    "run_id": "5375bd3b-f821-42f4-b5b0-b6117245703a",
                },
            )
            filesystem = await router.call("files__list_directory", {"path": str(task.FIXTURES)})
            reports = await router.call("reports__list_directory", {})
            assert not filesystem.isError and not reports.isError
            assert "order.txt" in str(filesystem.content)
            assert reports.structuredContent == {
                "result": ["report-5375bd3bf82142f4b5b0b6117245703a.json"]
            }
            assert not any(server.closed for server in router.servers.values())
        assert all(server.closed for server in router.servers.values())

    asyncio.run(run())


@pytest.mark.parametrize("scenario", ["normal", "reports_offline"])
def test_day_20_agent_gets_merged_catalog(report_directory, monkeypatch, scenario) -> None:
    settings = Settings(
        _env_file=None, aiac_llm_mode="live", aiac_llm_model="test-model", openai_api_key="test-key"
    )
    monkeypatch.setattr(web, "Settings", lambda: settings)
    calls = 0

    async def complete(
        payload: dict[str, Any], settings: Settings, *, timeout_seconds: float
    ) -> reasoning.ReasoningResult:
        nonlocal calls
        calls += 1
        names = [item["name"] for item in payload["tools"]]
        expected = {"files__list_directory", task.READ, task.LOOKUP}
        if scenario == "normal":
            expected.update({"reports__list_directory", task.SUMMARIZE, task.SAVE})
        assert set(names) == expected
        assert len(names) == len(expected)
        if calls == 1:
            name, arguments = task.READ, {"path": "order.txt"}
        elif calls == 2:
            name, arguments = task.LOOKUP, json.loads(payload["input"][-1]["output"])
        elif calls == 3 and scenario == "normal":
            name = task.SUMMARIZE
            arguments = {"orders": [json.loads(payload["input"][-1]["output"])]}
        elif calls == 4 and scenario == "normal":
            name = task.SAVE
            arguments = {
                "report": json.loads(payload["input"][-1]["output"]),
                "run_id": payload["input"][0]["content"].split("run_id=")[-1].rstrip("."),
            }
        else:
            message = "Отчёт не сохранён." if scenario == "reports_offline" else "Отчёт сохранён."
            return reasoning.ReasoningResult({}, message, "test-model", "completed", 0)
        return reasoning.ReasoningResult(
            {
                "output": [
                    {
                        "type": "function_call",
                        "name": name,
                        "arguments": json.dumps(arguments),
                        "call_id": f"call_{calls}",
                    }
                ]
            },
            "",
            "test-model",
            "completed",
            0,
        )

    monkeypatch.setattr(reasoning, "complete", complete)
    with TestClient(web.app) as client:
        page = client.post(URL, data={"scenario": scenario, "orchestration_mode": "agent"})
    assert page.status_code == 200
    expected_calls = task.FLOW if scenario == "normal" else task.FLOW[:2]
    assert calls == len(expected_calls) + 1
    assert tuple(re.findall(r"<summary>\d+\. (\w+)</summary>", page.text)) == expected_calls
    assert ("Отчёт сохранён</h2>" in page.text) == (scenario == "normal")
    assert ("Отчёт не сохранён." in page.text) == (scenario == "reports_offline")
    assert "test-key" not in page.text
