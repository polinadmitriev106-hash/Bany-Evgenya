"""Сценарий «Сделать ролик», шаг 4 и запуск: подпись (своя / ИИ / без), подтверждение с ценой, очередь."""

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import editor
from app.bot import keyboards, texts
from app.bot.states import MakeVideo
from app.config import Settings
from app.llm.base import LLMProvider
from app.models import Aspect, Template, User
from app.services import billing, jobs
from app.video.registry import ai_available, is_ai

MAX_AI_TRIES = 3


def price_text(provider: str, user: User, settings: Settings) -> str:
    free, credits = billing.quote_cost(provider, user, settings)
    return "1 бесплатный ролик" if free else texts.credits_word(credits)


async def show_confirm(message: Message, state: FSMContext, user: User, settings: Settings) -> None:
    await state.set_state(MakeVideo.confirm)
    data = await state.get_data()
    provider = data.get("provider", "demo")
    can_pay = billing.can_afford(provider, user, settings)
    text = texts.CONFIRM.format(
        template=texts.TEMPLATE_NAMES[data["template"]], photos=len(data["photos"]), aspect=data["aspect"],
        caption=data.get("caption_title") or "без подписи", kind=texts.KIND_NAMES.get(provider, provider),
        price=price_text(provider, user, settings),
    ) + ("" if can_pay else texts.NOT_ENOUGH)
    toggle = None
    if ai_available(settings):
        toggle = "🎞 Сделать обычный ролик" if is_ai(provider) else f"✨ Сделать ИИ-видео ({settings.COST_AI} кредитов)"
    await message.answer(text, reply_markup=keyboards.confirm(can_pay, toggle))


async def _ai_variant(message: Message, state: FSMContext, llm: LLMProvider, settings: Settings,
                      edit: bool) -> None:
    data = await state.get_data()
    tries = data.get("ai_tries", 0) + 1
    caption = await editor.generate_caption(llm, data["description"], tries, settings.LLM_TIMEOUT_SEC)
    await state.update_data(ai_tries=tries, caption_title=caption.title, post_text=caption.full_post())
    text = texts.AI_RESULT.format(title=caption.title, post=caption.full_post())
    kb = keyboards.ai_variant(can_retry=tries < MAX_AI_TRIES)
    if edit:  # ответы ИИ шлём без parse_mode, чтобы разметка из модели ничего не сломала
        await message.edit_text(text, reply_markup=kb, parse_mode=None)
    else:
        await message.answer(text, reply_markup=kb, parse_mode=None)


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="video_finish")

    @router.callback_query(MakeVideo.caption_mode, F.data.startswith("cap:"))
    async def cb_caption_mode(callback: CallbackQuery, state: FSMContext, user: User, settings: Settings) -> None:
        mode = callback.data.split(":", 1)[1]
        await callback.answer()
        if mode == "none":
            await state.update_data(caption_title=None, post_text=None)
            await show_confirm(callback.message, state, user, settings)
            return
        await state.update_data(caption_mode=mode, ai_tries=0)
        await state.set_state(MakeVideo.caption_input)
        await callback.message.answer(texts.ASK_OWN_CAPTION if mode == "own" else texts.ASK_DESCRIPTION)

    @router.message(MakeVideo.caption_input, F.text, ~F.text.startswith("/"))
    async def on_caption_text(message: Message, state: FSMContext, user: User, settings: Settings,
                              llm: LLMProvider) -> None:
        data = await state.get_data()
        if data.get("caption_mode") == "own":
            await state.update_data(caption_title=editor.cut_title(message.text), post_text=None)
            await show_confirm(message, state, user, settings)
            return
        await state.update_data(description=message.text[:500], ai_tries=0)
        wait = await message.answer(texts.AI_THINKING)
        await _ai_variant(wait, state, llm, settings, edit=True)

    @router.callback_query(MakeVideo.caption_input, F.data == "ai:again")
    async def cb_ai_again(callback: CallbackQuery, state: FSMContext, llm: LLMProvider, settings: Settings) -> None:
        data = await state.get_data()
        if data.get("ai_tries", 0) >= MAX_AI_TRIES or not data.get("description"):
            await callback.answer(texts.AI_NO_MORE, show_alert=True)
            return
        await callback.answer()
        await _ai_variant(callback.message, state, llm, settings, edit=True)

    @router.callback_query(MakeVideo.caption_input, F.data == "ai:take")
    async def cb_ai_take(callback: CallbackQuery, state: FSMContext, user: User, settings: Settings) -> None:
        await callback.answer()
        await show_confirm(callback.message, state, user, settings)

    @router.callback_query(MakeVideo.confirm, F.data == "toggle_ai")
    async def cb_toggle_ai(callback: CallbackQuery, state: FSMContext, user: User, settings: Settings) -> None:
        data = await state.get_data()
        new = "demo" if is_ai(data.get("provider", "demo")) else "replicate"
        if is_ai(new) and len(data["photos"]) > settings.AI_MAX_PHOTOS:
            await callback.answer(texts.AI_TOO_MANY_PHOTOS.format(n=settings.AI_MAX_PHOTOS), show_alert=True)
            return
        await state.update_data(provider=new)
        await callback.answer()
        await show_confirm(callback.message, state, user, settings)

    @router.callback_query(MakeVideo.confirm, F.data == "go")
    async def cb_go(callback: CallbackQuery, state: FSMContext, user: User, session: AsyncSession,
                    settings: Settings, worker) -> None:
        data = await state.get_data()
        if await jobs.user_has_active_job(session, user.id):
            await callback.answer(texts.ACTIVE_JOB, show_alert=True)
            return
        if not await jobs.can_start(session, user.id):
            await callback.answer(texts.TOO_FAST, show_alert=True)
            return
        new = jobs.NewJob(template=Template(data["template"]), aspect=Aspect(data["aspect"]),
                          provider=data.get("provider", "demo"), photo_file_ids=data["photos"],
                          caption_title=data.get("caption_title"), post_text=data.get("post_text"))
        try:
            job = await jobs.create_job(session, user, new, settings)
        except billing.InsufficientFunds:
            await session.refresh(user)
            await callback.answer()
            await callback.message.answer(texts.NOT_ENOUGH.strip(), reply_markup=keyboards.topup_button())
            return
        await callback.answer()
        await state.clear()
        position = await jobs.get_queue_position(session, job)
        status = await callback.message.answer(texts.QUEUED.format(n=position))
        job.status_chat_id, job.status_message_id = status.chat.id, status.message_id
        await session.commit()
        worker.enqueue(job.id)

    return router
