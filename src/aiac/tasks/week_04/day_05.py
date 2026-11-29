"""Route a single order workflow across three independent MCP servers."""

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from mcp import StdioServerParameters
from mcp.types import TextContent

from aiac.agents.mcp_router import TRANSPORT_ERRORS, Router, ServerSpec, ServerStatus, connect
from aiac.agents.simple import SimpleAgent
from aiac.config import ROOT, Settings
from aiac.llm.client import ModelError
from aiac.tasks.week_04.day_01 import SERVER
from aiac.tasks.week_04.orders_server import Order, OrderNotFound
from aiac.tasks.week_04.pipeline_server import DIRECTORY, OrderSummary, SavedReport

Scenario = Literal["normal", "reports_offline"]
Mode = Literal["automatic", "agent"]
FIXTURES = ROOT / "docs/scenarios/week_04/day_05"
READ = "files__read_text_file"
LOOKUP = "orders__get_order"
SUMMARIZE = "reports__summarize_orders"
SAVE = "reports__save_report"
FLOW = (READ, LOOKUP, SUMMARIZE, SAVE)


def server_specs(scenario: Scenario, directory: Path) -> list[ServerSpec]:
    return [
        ServerSpec(
            "files",
            StdioServerParameters(
                command="node",
                args=[str(SERVER), "--read-only", "--confine-roots", str(FIXTURES)],
                cwd=FIXTURES,
            ),
            frozenset({"read_text_file", "list_directory"}),
        ),
        ServerSpec(
            "orders",
            StdioServerParameters(
                command=sys.executable, args=["-m", "aiac.tasks.week_04.orders_server"], cwd=ROOT
            ),
            frozenset({"get_order"}),
        ),
        ServerSpec(
            "reports",
            StdioServerParameters(
                command=sys.executable
                if scenario == "normal"
                else str(ROOT / "data/week_04/offline"),
                args=["-m", "aiac.tasks.week_04.pipeline_server"],
                env={"AIAC_DAY_19_DIRECTORY": str(directory)},
                cwd=ROOT,
            ),
            frozenset({"summarize_orders", "save_report", "list_directory"}),
        ),
    ]


@dataclass
class Call:
    name: str
    original: str
    arguments: dict[str, Any]
    output: dict[str, Any]


@dataclass
class Report:
    servers: list[ServerStatus] = field(default_factory=list)
    catalog: list[dict[str, str]] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    order: Order | None = None
    summary: OrderSummary | None = None
    file: SavedReport | None = None
    error: str | None = None
    model: str | None = None


async def execute(
    scenario: Scenario, *, settings: Settings | None = None, directory: Path = DIRECTORY
) -> Report:
    report = Report()
    async with connect(server_specs(scenario, directory)) as router:
        report.servers = list(router.servers.values())
        report.catalog = [
            {"alias": name, "server": route.server.name, "original": route.original}
            for name, route in sorted(router.routes.items())
            if route.server.available
        ]
        flow = Workflow(router, report)
        if settings is None:
            await flow.run()
        else:
            await flow.run_agent(settings)
    return report


@dataclass
class Workflow:
    router: Router
    report: Report
    run_id: UUID = field(default_factory=uuid4)
    order_id: int | None = None

    def arguments(self, name: str) -> dict[str, Any]:
        if name == READ:
            return {"path": "order.txt"}
        if name == LOOKUP:
            return {"order_id": self.order_id}
        if name == SUMMARIZE and self.report.order is not None:
            return {"orders": [self.report.order.model_dump()]}
        if name == SAVE and self.report.summary is not None:
            return {"report": self.report.summary.model_dump(), "run_id": str(self.run_id)}
        raise ValueError("Входные данные шага отсутствуют.")

    async def run(self) -> None:
        for name in FLOW:
            if not self.available(name):
                return
            await self.advance(name)
            if self.report.error:
                return

    async def run_agent(self, settings: Settings) -> None:
        if not self.available(READ):
            return
        schemas = sorted(self.router.schemas(), key=lambda schema: schema["name"])
        agent = SimpleAgent(
            settings,
            tools=[],
            external_tools=schemas,
            execute_external=self.dispatch,
            instructions=(
                "Выполни задачу строго по порядку: files__read_text_file с path=order.txt, "
                "orders__get_order с номером из прочитанного файла, затем "
                "reports__summarize_orders со списком из полученного заказа и reports__save_report "
                "с полученной сводкой и заданным run_id. Если инструменты reports отсутствуют, "
                "всё равно получи заказ и сообщи, что отчёт не сохранён. Не выдумывай результат."
            ),
        )
        try:
            result = await agent.run(f"Найди заказ из файла и сохрани отчёт. run_id={self.run_id}.")
            self.report.model = result.model
            if self.report.file is None and self.report.error is None:
                expected = FLOW[len(self.report.calls)]
                if self.available(expected):
                    self.report.error = result.error or f"Агент остановился до вызова {expected}."
        except ModelError as exc:
            self.report.error = str(exc)

    def available(self, name: str) -> bool:
        route = self.router.routes.get(name)
        if route is not None and route.server.available:
            return True
        server = name.split("__", 1)[0]
        self.report.error = f"Сервер {server} не предоставил {name}. Отчёт не сохранён."
        return False

    async def dispatch(self, name: str, raw: str) -> dict[str, Any]:
        if self.report.error or self.report.file:
            self.report.rejected.append(name)
            return {"error": self.report.error or "Сценарий завершён."}
        expected = FLOW[len(self.report.calls)]
        try:
            args = json.loads(raw)
        except (ValueError, RecursionError):
            args = None
        if name != expected or args != self.arguments(expected):
            self.report.rejected.append(name)
            self.report.error = f"Ожидался вызов {expected} с данными предыдущего шага."
            return {"error": self.report.error}
        return await self.advance(name)

    async def advance(self, name: str) -> dict[str, Any]:
        args = self.arguments(name)
        route = self.router.routes[name]
        output: dict[str, Any]
        try:
            sent = {"path": str(FIXTURES / "order.txt")} if name == READ else args
            result = await self.router.call(name, sent)
            if result.isError:
                raise ValueError("Сервер вернул ошибку инструмента.")
            if name == READ:
                text = "\n".join(
                    part.text for part in result.content if isinstance(part, TextContent)
                )
                match = re.fullmatch(r"Заказ № ([1-9][0-9]{0,5})\s*", text)
                if match is None:
                    raise ValueError("Номер заказа отсутствует.")
                self.order_id = int(match[1])
                output = {"order_id": self.order_id}
            else:
                output = self.accept(name, result.structuredContent or {})
        except (*TRANSPORT_ERRORS, ValueError):
            self.report.error = f"Вызов {name} завершился ошибкой. Отчёт не подтверждён."
            output = {"error": self.report.error}
        self.report.calls.append(Call(name, route.original, args, output))
        return output

    def accept(self, name: str, output: dict[str, Any]) -> dict[str, Any]:
        if name == LOOKUP:
            entry = output.get("result")
            if isinstance(entry, dict) and entry.get("error") == "order_not_found":
                raise ValueError(OrderNotFound.model_validate(entry).message)
            order = Order.model_validate(entry)
            if order.order_id != self.order_id:
                raise ValueError("Сервер вернул другой заказ.")
            self.report.order = order
            return order.model_dump()
        if name == SUMMARIZE:
            self.report.summary = OrderSummary.model_validate(output)
        else:
            saved = SavedReport.model_validate(output)
            if saved.filename != f"report-{self.run_id.hex}.json":
                raise ValueError("Неожиданное имя отчёта.")
            self.report.file = saved
        return output
