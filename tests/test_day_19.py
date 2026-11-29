import asyncio
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aiac.config import ROOT, Settings
from aiac.llm import reasoning
from aiac.tasks.week_04 import day_04 as pipeline
from aiac.web import app as web

URL = "/weeks/4/days/4/pipeline"


@pytest.fixture
def destination(monkeypatch):
    directory = ROOT / ".cache/tests"
    directory.mkdir(parents=True, exist_ok=True)
    execute = pipeline.execute
    with TemporaryDirectory(dir=directory) as temporary:
        path = Path(temporary)

        async def isolated(
            scenario: pipeline.Scenario, *, settings: Settings | None = None, directory: Path = path
        ):
            return await execute(scenario, directory=directory, settings=settings)

        monkeypatch.setattr(web.day_19, "execute", isolated)
        monkeypatch.setattr(web, "Settings", lambda: Settings(_env_file=None))
        yield path


@pytest.mark.parametrize(
    ("scenario", "status", "steps", "message"),
    [
        ("success", 200, pipeline.STEPS, "Отчёт сохранён"),
        ("empty", 200, pipeline.STEPS[:1], "Заказы не найдены."),
        ("processing_error", 422, pipeline.STEPS[:2], "Инструмент не смог построить сводку."),
    ],
)
def test_day_19_mcp_chain(destination, scenario, status, steps, message) -> None:
    with TestClient(web.app) as client:
        page = client.post(URL, data={"scenario": scenario})
    assert page.status_code == status
    assert message in page.text
    assert tuple(re.findall(r"<summary>(\w+) ·", page.text)) == steps
    files = list(destination.glob("report-*.json"))
    if scenario == "success":
        (saved,) = files
        assert saved.name in page.text
        assert json.loads(saved.read_text()) == {
            "order_count": 2,
            "totals": {"USD": "37.40", "EUR": "58.90"},
        }
    else:
        assert not files
        assert "Отчёт сохранён" not in page.text


@pytest.mark.parametrize("scenario", ["success", "empty", "processing_error"])
def test_day_19_agent_is_guarded(destination, monkeypatch, scenario: pipeline.Scenario) -> None:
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
        assert {t["name"] for t in payload["tools"]} == set(pipeline.STEPS)
        initial = payload["input"][0]["content"]
        run_id = re.search(r"[0-9a-f-]{36}", initial)[0]
        if calls == 1:
            name, args = "fetch_orders", {"scenario": scenario}
        elif calls == 2:
            output = json.loads(payload["input"][-1]["output"])
            name, args = "summarize_orders", {"orders": output["result"]}
        elif calls == 3:
            output = json.loads(payload["input"][-1]["output"])
            name, args = "save_report", {"report": output, "run_id": run_id}
        else:
            return reasoning.ReasoningResult({}, "Отчёт сохранён", "test-model", "completed", 0)
        return reasoning.ReasoningResult(
            {
                "output": [
                    {
                        "type": "function_call",
                        "name": name,
                        "arguments": json.dumps(args),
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
        page = client.post(URL, data={"scenario": scenario, "pipeline_mode": "agent"})
    expected = {"success": 3, "empty": 1, "processing_error": 2}[scenario]
    assert calls == 4
    assert tuple(re.findall(r"<summary>(\w+) ·", page.text)) == pipeline.STEPS[:expected]
    assert ("Отчёт сохранён" in page.text) == (scenario == "success")
    assert len(list(destination.glob("report-*.json"))) == int(scenario == "success")
    assert ("Отклонённые вызовы агента" in page.text) == (scenario != "success")


def test_day_19_save_failure_stops_chain(destination) -> None:
    blocked = destination / "not-a-directory"
    blocked.touch()
    report = asyncio.run(pipeline.execute("success", directory=blocked))
    assert report.stopped_at == "save_report"
    assert [step.status for step in report.steps] == ["ok", "ok", "error"]
    assert report.file is None and report.summary is None
