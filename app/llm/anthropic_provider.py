"""Anthropic (Claude) через официальный SDK."""

import anthropic

from app.llm.base import LLMError

# Адрес по умолчанию. Передаём его всегда, а не полагаемся на переменные окружения машины:
# на этой машине в ANTHROPIC_BASE_URL лежит свой шлюз, и SDK молча ходил бы туда, даже когда
# в .env указан обычный ключ Anthropic. Тест test_anthropic_request_format это и поймал.
API_URL = "https://api.anthropic.com"


class AnthropicLLM:
    name = "anthropic"

    def __init__(self, api_key: str, model: str, timeout: float = 30, http_client=None,
                 base_url: str = ""):
        # max_retries=1: один повтор при сбое сети, дальше включится запасной ответ
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout, max_retries=1,
                                               base_url=base_url or API_URL, http_client=http_client)
        self.model = model

    async def complete(self, system: str, user: str, max_tokens: int = 600) -> str:
        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.APIError as exc:
            raise LLMError(f"anthropic: {type(exc).__name__}") from exc
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        if not text:
            raise LLMError("anthropic: пустой ответ")
        return text
