"""Portas do núcleo do helpdesk: o que as features precisam do mundo externo, sem saber quem atende.

Só abstrações (Protocol). Erros concretos ficam com quem os define e levanta.
"""

from collections.abc import AsyncIterator
from datetime import date
from typing import Protocol

from .schemas import Ticket


class LLMGateway(Protocol):
    """Executa uma tarefa numa capacidade lógica de IA."""

    async def complete(self, capability: str, task: str, content: str) -> str:
        """Devolve o texto gerado, inteiro."""
        ...

    def stream(self, capability: str, task: str, content: str) -> AsyncIterator[str]:
        """Devolve o texto gerado aos poucos, trecho a trecho, à medida que o modelo gera."""
        ...


class TicketSource(Protocol):
    """Fornece os tickets criados num período (datas inclusivas), na ordem de origem."""

    def in_period(self, start: date, end: date) -> list[Ticket]: ...
