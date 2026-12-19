"""Общий интерфейс LLM-провайдеров."""

from typing import Protocol


class LLMError(RuntimeError):
    """Модель не ответила или ответила ошибкой."""


class LLMProvider(Protocol):
    name: str

    async def complete(self, system: str, user: str, max_tokens: int = 600) -> str:
        """Отправляет системный промпт и сообщение пользователя, возвращает текст ответа."""
        ...
