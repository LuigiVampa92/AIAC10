"""MCP tools for collecting and storing snapshots of the mock orders API."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from mcp.server.fastmcp import FastMCP
from pydantic import AwareDatetime, BaseModel, Field

from aiac.config import ROOT
from aiac.tasks.week_04.orders_server import ORDERS, Order, OrderNotFound, get_order

server = FastMCP("order-observations")
DATABASE = ROOT / "data/week_04/day_03/observations.sqlite3"


class Observation(BaseModel):
    id: UUID
    collected_at: AwareDatetime
    orders: Annotated[list[Order], Field(min_length=1)]


class Observations(BaseModel):
    items: list[Observation]


class Saved(BaseModel):
    id: UUID
    inserted: bool


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    path = Path(os.environ.get("AIAC_DAY_18_DATABASE", str(DATABASE)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=3)) as connection, connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS observations (
                id TEXT PRIMARY KEY, collected_at TEXT NOT NULL, snapshot TEXT NOT NULL
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS observations_time ON observations(collected_at)"
        )
        yield connection


@server.tool()
def collect_orders(increase_amounts: bool = False) -> Observation:
    """Получить один снимок учебных заказов."""
    orders = []
    for number in ORDERS:
        order = get_order(number)
        if isinstance(order, OrderNotFound):
            raise ValueError("Учебный API не вернул ожидаемый заказ.")
        if increase_amounts:
            order = order.model_copy(update={"amount": f"{Decimal(order.amount) + 10:.2f}"})
        orders.append(order)
    return Observation(id=uuid4(), collected_at=datetime.now(UTC), orders=orders)


@server.tool()
def save_observation(observation: Observation) -> Saved:
    """Сохранить снимок в SQLite. Повторная запись того же ID не создаёт дубль."""
    timestamp = observation.collected_at.astimezone(UTC).isoformat(timespec="microseconds")
    with database() as connection:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO observations VALUES (?, ?, ?)",
            (str(observation.id), timestamp, observation.model_dump_json()),
        )
        return Saved(id=observation.id, inserted=cursor.rowcount == 1)


@server.tool()
def read_observations(start: AwareDatetime, end: AwareDatetime) -> Observations:
    """Прочитать все сохранённые снимки в интервале [start, end)."""
    if start >= end:
        raise ValueError("Начало периода должно предшествовать концу.")
    with database() as connection:
        start_utc = start.astimezone(UTC).isoformat(timespec="microseconds")
        end_utc = end.astimezone(UTC).isoformat(timespec="microseconds")
        rows = connection.execute(
            """SELECT snapshot FROM observations WHERE collected_at >= ? AND collected_at < ?
               ORDER BY collected_at, id""",
            (start_utc, end_utc),
        )
        return Observations(items=[Observation.model_validate_json(row[0]) for row in rows])


if __name__ == "__main__":
    server.run(transport="stdio")
