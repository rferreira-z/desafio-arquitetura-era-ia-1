"""Portas do núcleo do helpdesk: o que as features precisam do mundo externo, sem saber quem atende.

Só abstrações (Protocol). Erros concretos ficam com quem os define e levanta.
"""

from datetime import date
from typing import Protocol

from .schemas import Ticket


class LLMGateway(Protocol):
    """Executa uma tarefa numa capacidade lógica de IA e devolve o texto gerado."""

    def complete(self, capability: str, task: str, content: str) -> str: ...


class TicketSource(Protocol):
    """Fornece os tickets criados num período (datas inclusivas), na ordem de origem."""

    def in_period(self, start: date, end: date) -> list[Ticket]: ...
