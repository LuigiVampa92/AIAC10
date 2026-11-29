"""Isolate stdio connections and route model-facing tool names."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from anyio import BrokenResourceError, ClosedResourceError, EndOfStream
from mcp import ClientSession, StdioServerParameters
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult

from aiac.agents.mcp_client import discover, function_schema

TRANSPORT_ERRORS = (
    TimeoutError,
    OSError,
    McpError,
    BrokenResourceError,
    ClosedResourceError,
    EndOfStream,
)


@dataclass(frozen=True)
class ServerSpec:
    name: str
    parameters: StdioServerParameters
    exposed: frozenset[str]


@dataclass
class ServerStatus:
    name: str
    available: bool = False
    closed: bool = False


@dataclass(frozen=True)
class Route:
    server: ServerStatus
    original: str
    session: ClientSession
    schema: dict[str, Any]


@dataclass
class Router:
    servers: dict[str, ServerStatus] = field(default_factory=dict)
    routes: dict[str, Route] = field(default_factory=dict)

    def schemas(self) -> list[dict[str, Any]]:
        return [route.schema for route in self.routes.values() if route.server.available]

    async def call(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        route = self.routes[name]
        if not route.server.available or route.server.closed:
            raise ConnectionError(f"Сервер {route.server.name} недоступен.")
        return await route.session.call_tool(route.original, arguments)


@asynccontextmanager
async def connect(specs: list[ServerSpec]) -> AsyncIterator[Router]:
    router = Router(servers={spec.name: ServerStatus(spec.name) for spec in specs})
    stop = asyncio.Event()
    ready = [asyncio.Event() for _ in specs]
    workers = [
        asyncio.create_task(serve(spec, router, event, stop))
        for spec, event in zip(specs, ready, strict=True)
    ]
    try:
        await asyncio.gather(*(event.wait() for event in ready))
        yield router
    finally:
        stop.set()
        await asyncio.gather(*workers)


async def serve(
    spec: ServerSpec, router: Router, ready: asyncio.Event, stop: asyncio.Event
) -> None:
    status = router.servers[spec.name]
    try:
        async with discover(spec.parameters) as (session, _, tools):
            for tool in tools:
                if tool.name not in spec.exposed:
                    continue
                alias = f"{spec.name}__{tool.name}"
                schema = {**function_schema(tool), "name": alias}
                router.routes[alias] = Route(status, tool.name, session, schema)
            status.available = True
            ready.set()
            await stop.wait()
    except* TRANSPORT_ERRORS:
        status.available = False
    finally:
        status.closed = True
        ready.set()
