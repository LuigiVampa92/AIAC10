"""Shared stdio session and tool discovery for MCP experiments."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta
from os import devnull
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import InitializeResult, Tool


@asynccontextmanager
async def discover(
    parameters: StdioServerParameters,
) -> AsyncIterator[tuple[ClientSession, InitializeResult, list[Tool]]]:
    with open(devnull, "w") as errlog:
        async with AsyncExitStack() as stack:
            async with asyncio.timeout(12):
                read, write = await stack.enter_async_context(stdio_client(parameters, errlog))
                session = await stack.enter_async_context(
                    ClientSession(read, write, read_timeout_seconds=timedelta(seconds=10))
                )
                info = await session.initialize()
                listing = await session.list_tools()
                tools = list(listing.tools)
                while listing.nextCursor:
                    listing = await session.list_tools(cursor=listing.nextCursor)
                    tools.extend(listing.tools)
            yield session, info, tools


def function_schema(tool: Tool) -> dict[str, Any]:
    return {
        "type": "function",
        "name": tool.name,
        "description": tool.description or "",
        "parameters": tool.inputSchema,
        "strict": False,
    }
