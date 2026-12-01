"""Adaptador único que fala com o AI Gateway (formato OpenAI). Só o ponto de composição o importa."""

import openai

from .. import config
from ..ports import GatewayError, LLMGateway


class GatewayClient(LLMGateway):
    def __init__(self) -> None:
        self._client = openai.OpenAI(base_url=f"{config.GATEWAY_URL}/v1", api_key=config.GATEWAY_API_KEY)

    def complete(self, capability: str, task: str, content: str) -> str:
        try:
            response = self._client.chat.completions.create(
                model=capability,
                max_tokens=config.MAX_OUTPUT_TOKENS,
                messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            )
        except openai.APIError as error:
            raise GatewayError(str(error)) from error
        return response.choices[0].message.content
