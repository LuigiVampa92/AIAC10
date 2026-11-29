"""Look up orders through the project's own MCP server."""

import json
import sys
from dataclasses import dataclass
from typing import Any, Literal

from mcp import ClientSession, StdioServerParameters
from mcp.shared.exceptions import McpError

from aiac.agents.mcp_client import discover, function_schema
from aiac.agents.simple import AgentResult, SimpleAgent
from aiac.config import ROOT, Settings
from aiac.llm.client import ModelError

Action = Literal["direct", "agent"]
TOOL = "get_order"
INSTRUCTIONS = (
    "Ты помощник по заказам. Чтобы узнать данные заказа, вызови get_order с номером "
    "из запроса. Сообщи номер, сумму и валюту из результата. Если инструмент вернул "
    "ошибку, передай её пользователю. Не придумывай данные."
)


@dataclass
class Report:
    schema: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    agent: AgentResult | None = None
    error: str | None = None


async def execute(action: Action, order_id: int, settings: Settings) -> Report:
    report = Report()
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "aiac.tasks.week_04.orders_server"],
        cwd=ROOT,
    )
    try:
        async with discover(parameters) as (session, _, available):
            tool = next((item for item in available if item.name == TOOL), None)
            if tool is None:
                report.error = "Сервер MCP не предоставил get_order."
                return report
            report.schema = function_schema(tool)
            if action == "direct":
                report.result = await call_order(session, {"order_id": order_id})
                if report.result.get("error") == "mcp_error":
                    report.error = report.result["message"]
                return report

            async def dispatch(name: str, arguments: str) -> dict[str, Any]:
                try:
                    args = json.loads(arguments)
                except (ValueError, RecursionError):
                    args = None
                if name != TOOL or not isinstance(args, dict):
                    return {"error": "invalid_arguments", "message": "Некорректные аргументы."}
                return await call_order(session, args)

            agent = SimpleAgent(
                settings,
                tools=[],
                external_tools=[report.schema],
                execute_external=dispatch,
                instructions=INSTRUCTIONS,
            )
            try:
                report.agent = await agent.run(f"Узнай сумму и валюту заказа № {order_id}.")
                report.error = report.agent.error
            except ModelError as exc:
                report.error = str(exc)
    except* (TimeoutError, OSError, McpError):
        report.error = "Сервер заказов MCP недоступен или не ответил."
    return report


async def call_order(session: ClientSession, args: dict[str, Any]) -> dict[str, Any]:
    try:
        response = await session.call_tool(TOOL, args)
    except (TimeoutError, McpError):
        return {"error": "mcp_error", "message": "Инструмент MCP недоступен или не ответил."}
    order = (response.structuredContent or {}).get("result")
    if response.isError or not isinstance(order, dict):
        return {"error": "mcp_error", "message": "Инструмент MCP не смог получить заказ."}
    return order
