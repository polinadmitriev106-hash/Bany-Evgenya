"""Выбор LLM по LLM_PROVIDER. Если ключа нет, берётся mock (и пишем предупреждение)."""

import logging

from app.config import Settings
from app.llm.base import LLMProvider
from app.llm.mock import MockLLM

log = logging.getLogger(__name__)


def get_llm(settings: Settings) -> LLMProvider:
    name = settings.LLM_PROVIDER.lower()
    t = settings.LLM_TIMEOUT_SEC
    if name == "anthropic" and settings.ANTHROPIC_API_KEY:
        from app.llm.anthropic_provider import AnthropicLLM

        return AnthropicLLM(settings.ANTHROPIC_API_KEY, settings.ANTHROPIC_MODEL, t,
                            base_url=settings.ANTHROPIC_BASE_URL)
    if name == "gigachat" and settings.GIGACHAT_AUTH_KEY:
        from app.llm.gigachat import GigaChatLLM

        return GigaChatLLM(settings.GIGACHAT_AUTH_KEY, settings.GIGACHAT_SCOPE, settings.GIGACHAT_MODEL,
                           verify=settings.GIGACHAT_VERIFY_SSL, timeout=t)
    if name == "openai_compat" and settings.OPENAI_COMPAT_API_KEY and settings.OPENAI_COMPAT_BASE_URL:
        from app.llm.openai_compat import OpenAICompatLLM

        return OpenAICompatLLM(settings.OPENAI_COMPAT_BASE_URL, settings.OPENAI_COMPAT_API_KEY,
                               settings.OPENAI_COMPAT_MODEL, t,
                               reasoning=settings.OPENAI_COMPAT_REASONING)
    if name != "mock":
        log.warning("LLM_PROVIDER=%s, но ключ не задан: работаю в режиме mock", name)
    return MockLLM()
