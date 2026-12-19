"""Свободный текст вне сценария: отвечает ассистент. Этот роутер подключается последним."""

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, Message

from app.ai import assistant
from app.bot import texts
from app.config import Settings
from app.llm.base import LLMProvider

# лимитер общий на процесс: счётчик вопросов не должен сбрасываться при перезапуске бота
limiter = assistant.RateLimiter(limit=10, period=600)  # 10 вопросов за 10 минут


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="assistant")

    @router.message(StateFilter(None), F.text & ~F.text.startswith("/"))
    async def on_free_text(message: Message, llm: LLMProvider, settings: Settings) -> None:
        if not limiter.allow(message.from_user.id):
            await message.answer(texts.ASK_LIMIT)
            return
        await message.bot.send_chat_action(message.chat.id, "typing")
        reply = await assistant.answer(llm, message.text, settings.LLM_TIMEOUT_SEC)
        await message.answer(reply, parse_mode=None)  # ответ модели без разметки

    @router.callback_query()
    async def on_stale_button(callback: CallbackQuery) -> None:
        """Кнопка из старого сообщения (сценарий уже закончился или отменён)."""
        await callback.answer(texts.STALE_BUTTON, show_alert=True)

    return router
