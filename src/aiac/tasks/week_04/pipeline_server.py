"""Three MCP tools for an order report pipeline."""

import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

from aiac.config import ROOT
from aiac.tasks.week_04.orders_server import ORDERS, Order, get_order

server = FastMCP("orders-pipeline")
DIRECTORY = ROOT / "data/week_04/day_04"
Scenario = Literal["success", "empty", "processing_error"]


class OrderSummary(BaseModel):
    order_count: int
    totals: dict[str, str]


class SavedReport(BaseModel):
    filename: str


@server.tool()
def fetch_orders(scenario: Scenario) -> list[Order]:
    """Получить тестовые заказы для выбранного сценария."""
    if scenario == "empty":
        return []
    orders = []
    for number in ORDERS:
        order = get_order(number)
        if not isinstance(order, Order):
            raise ValueError("Учебный API не вернул ожидаемый заказ.")
        orders.append(order)
    if scenario == "processing_error" and orders:
        orders[0] = orders[0].model_copy(update={"amount": "некорректная сумма"})
    return orders


@server.tool()
def summarize_orders(orders: list[Order]) -> OrderSummary:
    """Посчитать заказы и сумму по каждой валюте."""
    if not orders:
        raise ValueError("Нет заказов для обработки.")
    totals: dict[str, Decimal] = {}
    for order in orders:
        try:
            amount = Decimal(order.amount)
        except InvalidOperation:
            raise ValueError("Сумма заказа должна быть числом.") from None
        if not amount.is_finite():
            raise ValueError("Сумма заказа должна быть конечным числом.")
        totals[order.currency] = totals.get(order.currency, Decimal(0)) + amount
    return OrderSummary(
        order_count=len(orders),
        totals={currency: f"{amount:.2f}" for currency, amount in totals.items()},
    )


@server.tool()
def save_report(report: OrderSummary, run_id: UUID) -> SavedReport:
    """Атомарно сохранить сводку в JSON с уникальным именем запуска."""
    directory = report_directory()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"report-{run_id.hex}.json"
    temporary = None
    try:
        with NamedTemporaryFile(dir=directory, mode="w", encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(report.model_dump_json(indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return SavedReport(filename=target.name)


def report_directory() -> Path:
    directory = Path(os.environ.get("AIAC_DAY_19_DIRECTORY", str(DIRECTORY))).resolve()
    if not directory.is_relative_to(ROOT):
        raise ValueError("Каталог отчётов должен находиться внутри проекта.")
    return directory


@server.tool()
def list_directory() -> list[str]:
    """Показать имена последних сохранённых отчётов."""
    reports = sorted(
        report_directory().glob("report-*.json"), key=lambda path: path.stat().st_mtime
    )
    return [path.name for path in reports[-10:]]


if __name__ == "__main__":
    server.run(transport="stdio")
