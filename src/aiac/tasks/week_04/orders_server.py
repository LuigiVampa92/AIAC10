"""A stdio MCP server backed by a mock HTTP orders API."""

from typing import Annotated, Literal

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

server = FastMCP("orders")


class Order(BaseModel):
    order_id: int
    amount: str
    currency: str


class OrderNotFound(BaseModel):
    error: Literal["order_not_found"] = "order_not_found"
    message: str


OrderId = Annotated[int, Field(ge=1, le=999999, description="Положительный номер заказа.")]
ORDERS = {
    1648: Order(order_id=1648, amount="37.40", currency="USD"),
    1721: Order(order_id=1721, amount="58.90", currency="EUR"),
}


def mock_orders_api(request: httpx.Request) -> httpx.Response:
    if request.method != "GET":
        return httpx.Response(405)
    order = next(
        (item for number, item in ORDERS.items() if request.url.path == f"/orders/{number}"),
        None,
    )
    if order is None:
        return httpx.Response(404)
    return httpx.Response(200, json=order.model_dump())


@server.tool()
def get_order(order_id: OrderId) -> Order | OrderNotFound:
    """Получить сумму и валюту заказа из учебного API по его номеру."""
    with httpx.Client(
        transport=httpx.MockTransport(mock_orders_api),
        base_url="https://orders.example.test",
        timeout=3,
    ) as api:
        response = api.get(f"/orders/{order_id}")
    if response.status_code == 404:
        return OrderNotFound(message=f"Заказ № {order_id} не найден.")
    response.raise_for_status()
    return Order.model_validate(response.json())


if __name__ == "__main__":
    server.run(transport="stdio")
