import json

from .ports import LLMGateway, ModelOutputError
from .schemas import Classification, TicketInput

CATEGORIES = {"delivery", "payment", "exchange_return", "product_defect", "other"}
PRIORITIES = {"low", "medium", "high"}


class Classifier:
    def __init__(self, gateway: LLMGateway, capability: str) -> None:
        self._gateway = gateway
        self._capability = capability

    def classify(self, ticket: TicketInput) -> Classification:
        data = json.loads(self._gateway.complete(self._capability, "classify", ticket.text))
        if data.get("category") not in CATEGORIES or data.get("priority") not in PRIORITIES:
            raise ModelOutputError("Classificação fora dos valores permitidos")
        return Classification(ticket_id=ticket.ticket_id, **data)
