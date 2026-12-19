"""/start, /help и главное меню."""

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import keyboards, texts
from app.bot.handlers.payments import show_topup
from app.bot.states import LeaveLead
from app.config import Settings
from app.models import User


def balance_line(user: User) -> str:
    if user.free_left > 0:
        return texts.WELCOME_GIFT.format(n=user.free_left)
    return f"💰 Кредитов на балансе: {user.credits}"


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="start")

    @router.message(CommandStart())
    async def cmd_start(message: Message, command: CommandObject, state: FSMContext, user: User,
                        session: AsyncSession, settings: Settings) -> None:
        await state.clear()
        # имя нужно только для обращения; после /delete_me сохраняем его заново лишь при новом /start
        user.first_name = message.from_user.first_name
        user.username = message.from_user.username
        user.deleted_at = None
        await session.commit()
        if command.args == "topup":  # ссылка t.me/<бот>?start=topup с сайта
            await show_topup(message, settings)
            return
        if command.args in ("order", "lead"):  # ссылка t.me/<бот>?start=order с сайта: сразу заявка
            await message.answer(f"{texts.LEAD_START}\n\n{texts.LEAD_ASK_NAME}")
            await state.set_state(LeaveLead.name)
            return
        name = f", {user.first_name}" if user.first_name else ""
        await message.answer(texts.WELCOME.format(name=name, balance=balance_line(user)),
                             reply_markup=keyboards.main_menu())

    @router.message(Command("help"))
    async def cmd_help(message: Message) -> None:
        await message.answer(texts.HELP, reply_markup=keyboards.main_menu())

    @router.callback_query(F.data == "help")
    async def cb_help(callback: CallbackQuery) -> None:
        await callback.answer()
        await callback.message.answer(texts.HELP, reply_markup=keyboards.main_menu())

    @router.callback_query(F.data == "cancel")
    async def cb_cancel(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.answer()
        await callback.message.answer(texts.CANCELLED, reply_markup=keyboards.main_menu())

    @router.message(Command("cancel"))
    async def cmd_cancel(message: Message, state: FSMContext) -> None:
        await state.clear()
        await message.answer(texts.CANCELLED, reply_markup=keyboards.main_menu())

    return router
