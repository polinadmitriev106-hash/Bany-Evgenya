"""Заявка на замер из бота: имя → телефон → что за баня → отправка мастеру."""

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import keyboards, texts
from app.bot.states import LeaveLead
from app.config import Settings
from app.models import User
from app.services import leads as leads_service


async def _ask_name(message: Message, state: FSMContext) -> None:
    await state.set_state(LeaveLead.name)
    await message.answer(f"{texts.LEAD_START}\n\n{texts.LEAD_ASK_NAME}")


async def _show_confirm(message: Message, state: FSMContext, comment: str | None) -> None:
    data = await state.get_data()
    await state.update_data(comment=comment)
    await state.set_state(LeaveLead.confirm)
    await message.answer(
        texts.LEAD_CONFIRM.format(name=data.get("name", ""), phone=data.get("phone", ""),
                                  comment=comment or texts.LEAD_NO_COMMENT),
        reply_markup=keyboards.lead_confirm(),
    )


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="lead")

    @router.message(Command("order"))
    async def cmd_order(message: Message, state: FSMContext) -> None:
        await state.clear()
        await _ask_name(message, state)

    @router.callback_query(F.data == "lead")
    async def cb_order(callback: CallbackQuery, state: FSMContext) -> None:
        await callback.answer()
        await state.clear()
        await _ask_name(callback.message, state)

    @router.callback_query(F.data == "lead:cancel")
    async def cb_lead_cancel(callback: CallbackQuery, state: FSMContext) -> None:
        await callback.answer()
        await state.clear()
        await callback.message.answer(texts.LEAD_CANCEL, reply_markup=keyboards.main_menu())

    @router.message(LeaveLead.name, F.text)
    async def on_name(message: Message, state: FSMContext, settings: Settings) -> None:
        name = leads_service.clean(message.text, leads_service.MAX_NAME)
        if len(name) < 2:
            await message.answer(texts.LEAD_BAD_NAME)
            return
        await state.update_data(name=name)
        await state.set_state(LeaveLead.phone)
        # образец номера — из настроек, чтобы текст не разошёлся с .env при смене телефона
        await message.answer(texts.LEAD_ASK_PHONE.format(phone=settings.SITE_PHONE))

    @router.message(LeaveLead.phone, F.text)
    async def on_phone(message: Message, state: FSMContext) -> None:
        phone = leads_service.clean(message.text, leads_service.MAX_PHONE)
        if not 10 <= len(leads_service.digits(phone)) <= 15:
            await message.answer(texts.LEAD_BAD_PHONE)
            return
        await state.update_data(phone=phone)
        await state.set_state(LeaveLead.comment)
        await message.answer(texts.LEAD_ASK_COMMENT, reply_markup=keyboards.lead_comment())

    @router.message(LeaveLead.comment, F.text)
    async def on_comment(message: Message, state: FSMContext) -> None:
        comment = leads_service.clean(message.text, leads_service.MAX_COMMENT)
        await _show_confirm(message, state, comment or None)

    @router.callback_query(LeaveLead.comment, F.data == "lead:skip")
    async def cb_skip_comment(callback: CallbackQuery, state: FSMContext) -> None:
        await callback.answer()
        await _show_confirm(callback.message, state, None)

    @router.callback_query(LeaveLead.confirm, F.data == "lead:send")
    async def cb_send(callback: CallbackQuery, state: FSMContext, session: AsyncSession, user: User,
                      settings: Settings) -> None:
        await callback.answer()
        data = await state.get_data()
        name = data.get("name") or ""
        phone = data.get("phone") or ""
        if not name or not phone:
            await state.clear()
            await callback.message.answer(texts.LEAD_CANCEL, reply_markup=keyboards.main_menu())
            return

        lead, delivered = await leads_service.create(
            session, settings, name=name, phone=phone, comment=data.get("comment"), source="bot", tg_id=user.tg_id
        )
        await state.clear()
        text = texts.LEAD_SENT.format(phone=lead.phone)
        if not delivered:
            text = f"{text}\n\n{texts.LEAD_SEND_FAILED}"
        await callback.message.answer(text, reply_markup=keyboards.main_menu())

    @router.message(StateFilter(LeaveLead), ~F.text)
    async def on_not_text(message: Message) -> None:
        await message.answer(texts.LEAD_ASK_TEXT)

    return router
