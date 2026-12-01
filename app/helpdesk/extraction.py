import json
import re

from .ports import LLMGateway
from .schemas import OrderData, TicketInput

ORDER_FORMAT = re.compile(r"^#\d{6}$")


class InvalidOrderNumber(Exception):
    """O modelo devolveu um número de pedido fora do formato #NNNNNN."""


class OrderExtractor:
    def __init__(self, gateway: LLMGateway, capability: str) -> None:
        self._gateway = gateway
        self._capability = capability

    async def extract(self, ticket: TicketInput) -> OrderData:
        data = json.loads(await self._gateway.complete(self._capability, "extract", ticket.text))
        order_number = data.get("order_number")
        if order_number is not None and not ORDER_FORMAT.match(order_number):
            raise InvalidOrderNumber("Número de pedido em formato inválido")
        return OrderData(ticket_id=ticket.ticket_id, order_number=order_number, product=data.get("product"))
