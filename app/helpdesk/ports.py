"""Portas do núcleo do helpdesk: o que as features precisam do mundo externo, sem saber quem atende."""

from typing import Protocol


class LLMGateway(Protocol):
    """Executa uma tarefa numa capacidade lógica de IA e devolve o texto gerado."""

    def complete(self, capability: str, task: str, content: str) -> str: ...


class GatewayError(Exception):
    """O gateway de IA não conseguiu atender a capacidade pedida."""


class ModelOutputError(Exception):
    """O modelo respondeu algo fora do contrato da tarefa."""
