from collections.abc import AsyncIterator

from .ports import LLMGateway
from .schemas import TicketInput


class ReplySuggester:
    def __init__(self, gateway: LLMGateway, capability: str) -> None:
        self._gateway = gateway
        self._capability = capability

    def stream(self, ticket: TicketInput) -> AsyncIterator[str]:
        """A sugestão chega em trechos, na ordem em que o modelo gera (ADR 0004, F2)."""
        return self._gateway.stream(self._capability, "suggest", ticket.text)
