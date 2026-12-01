import json

from .ports import LLMGateway
from .schemas import Classification, TicketInput

CATEGORIES = {"delivery", "payment", "exchange_return", "product_defect", "other"}
PRIORITIES = {"low", "medium", "high"}


class InvalidClassification(Exception):
    """O modelo devolveu categoria ou prioridade fora dos valores permitidos."""


class Classifier:
    def __init__(self, gateway: LLMGateway, capability: str) -> None:
        self._gateway = gateway
        self._capability = capability

    async def classify(self, ticket: TicketInput) -> Classification:
        data = json.loads(await self._gateway.complete(self._capability, "classify", ticket.text))
        if data.get("category") not in CATEGORIES or data.get("priority") not in PRIORITIES:
            raise InvalidClassification("Classificação fora dos valores permitidos")
        return Classification(ticket_id=ticket.ticket_id, **data)
