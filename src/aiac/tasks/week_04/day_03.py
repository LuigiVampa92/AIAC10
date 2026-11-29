"""Scheduled collection and aggregate reports through the observations MCP server."""

import asyncio
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from mcp import ClientSession, StdioServerParameters
from mcp.shared.exceptions import McpError

from aiac.agents.mcp_client import discover
from aiac.config import ROOT
from aiac.tasks.week_04.observations_server import DATABASE, Observation, Observations, Saved

DemoAction = Literal["reset", "change_amounts"]


@dataclass
class Summary:
    start: datetime
    end: datetime
    snapshots: int
    orders: int
    totals: dict[str, Decimal]


@dataclass
class Scheduler:
    collect_every: float = 5
    report_every: float = 15
    window: timedelta = timedelta(minutes=1)
    database: Path = DATABASE
    saved_runs: int = 0
    last_snapshot: Observation | None = None
    summary: Summary | None = None
    errors: dict[str, str] = field(default_factory=dict)
    amounts_increased: bool = False
    demo_started: datetime | None = None
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    async def demo_control(self, action: DemoAction) -> None:
        async with self._lock:
            if action == "change_amounts":
                self.amounts_increased = not self.amounts_increased
                return
            self.demo_started = datetime.now(UTC)
            self.saved_runs = 0
            self.last_snapshot = None
            self.summary = None
            self.errors.clear()
            self.amounts_increased = False

    async def run(self, stop: asyncio.Event) -> None:
        loop = asyncio.get_running_loop()
        started = loop.time()
        next_collect = started + self.collect_every
        next_report = started + self.report_every
        while not stop.is_set():
            delay = max(0, min(next_collect, next_report) - loop.time())
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
                return
            except TimeoutError:
                pass
            if stop.is_set():
                return
            now = loop.time()
            collect = now >= next_collect
            report = now >= next_report
            if not (collect or report):
                continue
            async with self._lock:
                await self.tick(collect=collect, report=report)
            finished = loop.time()
            if collect:
                next_collect = advance(next_collect, self.collect_every, finished)
            if report:
                next_report = advance(next_report, self.report_every, finished)

    async def tick(self, *, collect: bool, report: bool) -> None:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "aiac.tasks.week_04.observations_server"],
            cwd=ROOT,
            env={"AIAC_DAY_18_DATABASE": str(self.database)},
        )
        try:
            async with discover(parameters) as (session, _, _):
                if collect:
                    await self.collect(session)
                if report:
                    await self.build_report(session)
        except* (TimeoutError, OSError, McpError):
            if collect:
                self.errors["Сбор"] = "Нет соединения с MCP-сервером."
            if report:
                self.errors["Сводка"] = "Нет соединения с MCP-сервером."

    async def collect(self, session: ClientSession) -> None:
        try:
            snapshot = Observation.model_validate(
                await call(session, "collect_orders", {"increase_amounts": self.amounts_increased})
            )
            saved = Saved.model_validate(
                await call(
                    session, "save_observation", {"observation": snapshot.model_dump(mode="json")}
                )
            )
            if saved.id != snapshot.id:
                raise ValueError("Сервер вернул другой ID снимка.")
        except (TimeoutError, McpError, ValueError):
            self.errors["Сбор"] = "Не удалось подтвердить сохранение снимка через MCP."
            return
        if saved.inserted:
            self.saved_runs += 1
            self.last_snapshot = snapshot
        self.errors.pop("Сбор", None)

    async def build_report(self, session: ClientSession) -> None:
        end = datetime.now(UTC)
        start = end - self.window
        if self.demo_started is not None:
            start = max(start, self.demo_started)
        try:
            snapshots = Observations.model_validate(
                await call(
                    session,
                    "read_observations",
                    {"start": start.isoformat(), "end": end.isoformat()},
                )
            ).items
            totals: dict[str, Decimal] = {}
            for snapshot in snapshots:
                for order in snapshot.orders:
                    amount = Decimal(order.amount)
                    if not amount.is_finite():
                        raise ValueError("Недопустимая сумма заказа.")
                    totals[order.currency] = totals.get(order.currency, Decimal(0)) + amount
        except (TimeoutError, McpError, ValueError, InvalidOperation):
            self.errors["Сводка"] = "Не удалось получить сохранённые снимки через MCP."
            return
        self.summary = Summary(
            start, end, len(snapshots), sum(len(snapshot.orders) for snapshot in snapshots), totals
        )
        self.errors.pop("Сводка", None)


def advance(deadline: float, interval: float, now: float) -> float:
    """Advance to the next slot, skipping slots elapsed while a job was running."""
    slots = max(1, int((now - deadline) // interval) + 1)
    return deadline + slots * interval


async def call(
    session: ClientSession, name: str, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    result = await session.call_tool(name, arguments)
    if result.isError or result.structuredContent is None:
        raise ValueError(f"Некорректный результат инструмента {name}.")
    return result.structuredContent
