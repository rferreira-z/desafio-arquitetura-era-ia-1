"""Adaptador único que fala com o AI Gateway (formato OpenAI). Só o ponto de composição o importa."""

from collections.abc import AsyncIterator

import openai

from ..ports import LLMGateway


class GatewayUnavailable(Exception):
    """O gateway de IA não conseguiu atender a capacidade pedida (antes ou durante a geração)."""


def describe(error: openai.APIError) -> str:
    """Resumo curto da falha, sem repassar a mensagem interna do gateway ao cliente."""
    if isinstance(error, openai.APITimeoutError):
        return "o gateway não respondeu dentro do timeout"
    if isinstance(error, openai.APIStatusError):
        return f"o gateway respondeu {error.status_code} depois de esgotar retries e fallbacks"
    if isinstance(error, openai.APIConnectionError):
        return "falha de conexão com o gateway"
    return "a geração foi interrompida no meio"


class GatewayClient(LLMGateway):
    def __init__(self, base_url: str, api_key: str, max_output_tokens: int,
                 timeouts: dict[str, float]) -> None:
        # Sem retentativas aqui: quem retenta é o gateway (retentar em várias camadas multiplica).
        self._client = openai.AsyncOpenAI(base_url=f"{base_url}/v1", api_key=api_key, max_retries=0)
        self._max_output_tokens = max_output_tokens
        # Timeout explícito por capacidade: é o orçamento total da chamada do ponto de vista da
        # aplicação, já contando retries e fallbacks feitos dentro do gateway (ADR 0008).
        self._timeouts = timeouts

    def _request(self, capability: str, task: str, content: str) -> dict:
        return {
            "model": capability,
            "max_tokens": self._max_output_tokens,
            "messages": [{"role": "user", "content": f"TASK: {task}\n{content}"}],
            "timeout": self._timeouts[capability],
        }

    async def complete(self, capability: str, task: str, content: str) -> str:
        try:
            response = await self._client.chat.completions.create(**self._request(capability, task, content))
        except openai.APIError as error:  # inclui timeout e falha de conexão
            raise GatewayUnavailable(describe(error)) from error
        return response.choices[0].message.content

    async def stream(self, capability: str, task: str, content: str) -> AsyncIterator[str]:
        try:
            response = await self._client.chat.completions.create(
                **self._request(capability, task, content), stream=True)
            async for chunk in response:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except openai.APIError as error:  # inclui o erro no meio do stream e o timeout entre trechos
            raise GatewayUnavailable(describe(error)) from error
