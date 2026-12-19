"""/privacy и /delete_me."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import keyboards, texts
from app.config import Settings
from app.models import User
from app.services import cleanup, jobs


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="privacy")

    @router.message(Command("privacy"))
    async def cmd_privacy(message: Message, settings: Settings) -> None:
        await message.answer(texts.PRIVACY.format(days=settings.MEDIA_TTL_DAYS))

    @router.message(Command("delete_me"))
    async def cmd_delete_me(message: Message) -> None:
        await message.answer(texts.DELETE_CONFIRM, reply_markup=keyboards.delete_confirm())

    @router.callback_query(F.data == "delme:yes")
    async def cb_delete_me(callback: CallbackQuery, session: AsyncSession, user: User, settings: Settings) -> None:
        await callback.answer()
        if await jobs.user_has_active_job(session, user.id):
            await callback.message.answer(texts.DELETE_WAIT)
            return
        await cleanup.delete_user_data(session, user, settings)
        await callback.message.edit_text(texts.DELETE_DONE)

    return router
