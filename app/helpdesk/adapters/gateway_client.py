"""Adaptador único que fala com o AI Gateway (formato OpenAI). Só o ponto de composição o importa."""

import openai

from ..ports import LLMGateway


class GatewayUnavailable(Exception):
    """O gateway de IA não conseguiu atender a capacidade pedida."""


class GatewayClient(LLMGateway):
    def __init__(self, base_url: str, api_key: str, max_output_tokens: int) -> None:
        # Sem retentativas aqui: quem retenta é o gateway (retentar em várias camadas multiplica).
        self._client = openai.OpenAI(base_url=f"{base_url}/v1", api_key=api_key,
                                     max_retries=0, timeout=120)
        self._max_output_tokens = max_output_tokens

    def complete(self, capability: str, task: str, content: str) -> str:
        try:
            response = self._client.chat.completions.create(
                model=capability,
                max_tokens=self._max_output_tokens,
                messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            )
        except openai.APIError as error:  # inclui timeout e falha de conexão
            raise GatewayUnavailable(str(error)) from error
        return response.choices[0].message.content
