"""/cabinet: одноразовая ссылка в личный кабинет на сайте."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, LinkPreviewOptions, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import texts
from app.config import Settings
from app.models import User
from app.services import auth


async def send_cabinet_link(message: Message, session: AsyncSession, user: User, settings: Settings) -> None:
    if not settings.site_is_public:
        await message.answer(texts.CABINET_NO_WEB)
        return
    token = await auth.create_login_token(session, user.id)
    url = f"{settings.BASE_URL.rstrip('/')}/login?token={token}"
    # превью отключено: иначе Telegram сам откроет ссылку (а GET всё равно токен не гасит)
    await message.answer(texts.CABINET.format(url=url), link_preview_options=LinkPreviewOptions(is_disabled=True))


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="cabinet")

    @router.message(Command("cabinet"))
    async def cmd_cabinet(message: Message, session: AsyncSession, user: User, settings: Settings) -> None:
        await send_cabinet_link(message, session, user, settings)

    @router.callback_query(F.data == "cabinet")
    async def cb_cabinet(callback: CallbackQuery, session: AsyncSession, user: User, settings: Settings) -> None:
        await callback.answer()
        await send_cabinet_link(callback.message, session, user, settings)

    return router
