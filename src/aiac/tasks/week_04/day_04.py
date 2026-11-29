"""Run a guarded chain of three tools on one MCP connection."""

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.shared.exceptions import McpError
from pydantic import TypeAdapter

from aiac.agents.mcp_client import discover, function_schema
from aiac.agents.simple import SimpleAgent
from aiac.config import ROOT, Settings
from aiac.llm.client import ModelError
from aiac.tasks.week_04.orders_server import Order
from aiac.tasks.week_04.pipeline_server import DIRECTORY, OrderSummary, SavedReport
from aiac.tasks.week_04.pipeline_server import Scenario as Scenario

Mode = Literal["automatic", "agent"]
STEPS = ("fetch_orders", "summarize_orders", "save_report")
FAILURES = {
    "fetch_orders": "Не удалось получить заказы.",
    "summarize_orders": "Инструмент не смог построить сводку. Проверьте суммы заказов.",
    "save_report": "MCP не подтвердил сохранение отчёта.",
}
ORDER_LIST = TypeAdapter(list[Order])


@dataclass
class Step:
    name: str
    arguments: dict[str, Any]
    status: Literal["pending", "ok", "empty", "error"] = "pending"
    output: Any = None


@dataclass
class Report:
    steps: list[Step] = field(default_factory=list)
    blocked_calls: list[str] = field(default_factory=list)
    stopped_at: str | None = None
    reason: str | None = None
    model: str | None = None
    summary: OrderSummary | None = None
    file: SavedReport | None = None


async def execute(
    scenario: Scenario, *, directory: Path = DIRECTORY, settings: Settings | None = None
) -> Report:
    report = Report()
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "aiac.tasks.week_04.pipeline_server"],
        cwd=ROOT,
        env={"AIAC_DAY_19_DIRECTORY": str(directory)},
    )
    try:
        async with discover(parameters) as (session, _, tools):
            if not set(STEPS).issubset(tool.name for tool in tools):
                report.stopped_at = "Подключение"
                report.reason = "MCP-сервер не предоставил все три инструмента."
            else:
                pipeline = Pipeline(session, scenario, report)
                if settings is None:
                    await pipeline.run()
                else:
                    schemas = [function_schema(tool) for tool in tools if tool.name in STEPS]
                    await pipeline.run_agent(settings, schemas)
    except* (TimeoutError, OSError, McpError):
        if report.file is None and report.reason is None:
            if report.steps and report.steps[-1].status == "pending":
                report.steps[-1].status = "error"
                report.stopped_at = report.steps[-1].name
            else:
                report.stopped_at = "Подключение"
            report.reason = "Не удалось установить или удержать соединение с MCP."
    return report


@dataclass
class Pipeline:
    session: ClientSession
    scenario: Scenario
    report: Report
    run_id: UUID = field(default_factory=uuid4)

    async def run(self) -> None:
        for name in STEPS:
            await self.advance(name)
            if self.report.reason:
                break

    async def run_agent(self, settings: Settings, schemas: list[dict[str, Any]]) -> None:
        agent = SimpleAgent(
            settings,
            tools=[],
            external_tools=schemas,
            execute_external=self.dispatch,
            instructions=(
                "Построй отчёт по заказам. По порядку вызови fetch_orders, summarize_orders "
                "и save_report. Используй аргументы из результата предыдущего шага. "
                "После пустой выборки или ошибки прекрати вызовы и сообщи причину."
            ),
        )
        try:
            result = await agent.run(
                f"Запусти цепочку для сценария {self.scenario}. "
                f"Для save_report используй run_id {self.run_id}."
            )
            self.report.model = result.model
            if self.report.file is None and self.report.reason is None:
                self.stop(STEPS[len(self.report.steps)], result.error or "Агент завершил цепочку.")
        except ModelError as exc:
            self.stop("Запуск агента", str(exc))

    async def dispatch(self, name: str, arguments: str) -> dict[str, Any]:
        if self.report.reason or self.report.file:
            self.report.blocked_calls.append(name)
            return {"error": self.report.reason or "Цепочка уже завершена."}
        expected = STEPS[len(self.report.steps)]
        try:
            args = json.loads(arguments)
        except (ValueError, RecursionError):
            args = None
        if name != expected or args != self.arguments(expected):
            self.report.blocked_calls.append(name)
            self.stop(expected, "Агент нарушил порядок вызовов или изменил входные данные.")
            return {"error": self.report.reason}
        return await self.advance(name)

    def arguments(self, name: str) -> dict[str, Any]:
        if name == "fetch_orders":
            return {"scenario": self.scenario}
        previous = self.report.steps[-1].output
        if name == "summarize_orders":
            return {"orders": previous["result"]}
        return {"report": previous, "run_id": str(self.run_id)}

    def stop(self, name: str, reason: str) -> None:
        self.report.stopped_at = name
        self.report.reason = reason

    async def advance(self, name: str) -> dict[str, Any]:
        step = Step(name, self.arguments(name))
        self.report.steps.append(step)
        try:
            result = await self.session.call_tool(name, step.arguments)
            if result.isError or result.structuredContent is None:
                raise ValueError("MCP не вернул структурированный результат.")
            step.output = result.structuredContent
            if name == "fetch_orders":
                orders = ORDER_LIST.validate_python(step.output.get("result"))
                if not orders:
                    step.status = "empty"
                    self.stop(name, "Заказы не найдены.")
                    return {"result": [], "stop": self.report.reason}
            elif name == "summarize_orders":
                OrderSummary.model_validate(step.output)
            else:
                saved = SavedReport.model_validate(step.output)
                if saved.filename != f"report-{self.run_id.hex}.json":
                    raise ValueError("Неожиданное имя отчёта.")
                self.report.summary = OrderSummary.model_validate(step.arguments["report"])
                self.report.file = saved
            step.status = "ok"
            return result.structuredContent
        except (TimeoutError, McpError, ValueError):
            step.status = "error"
            self.stop(name, FAILURES[name])
            return {"error": self.report.reason}
