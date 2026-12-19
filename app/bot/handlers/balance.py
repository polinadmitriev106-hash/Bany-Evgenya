"""/balance и /history."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import keyboards, texts
from app.config import Settings
from app.models import Job, JobStatus, User
from app.services import billing, jobs


async def balance_text(session: AsyncSession, user: User, settings: Settings) -> str:
    text = texts.BALANCE.format(free=user.free_left, credits=user.credits, ai=settings.COST_AI)
    txs = await billing.last_transactions(session, user.id, 5)
    if txs:
        text += texts.BALANCE_TX_TITLE
        for tx in txs:
            parts = []
            if tx.delta_free:
                parts.append(f"{tx.delta_free:+d} бесплатн.")
            if tx.delta_credits:
                parts.append(f"{tx.delta_credits:+d} кр.")
            text += f"\n{tx.created_at:%d.%m %H:%M} {texts.TX_REASONS[tx.reason.value]}: {', '.join(parts)}"
    return text


def job_label(job: Job) -> str:
    return f"{job.created_at:%d.%m} {texts.TEMPLATE_NAMES[job.template.value]} {job.aspect.value}"


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="balance")

    @router.message(Command("balance"))
    async def cmd_balance(message: Message, session: AsyncSession, user: User, settings: Settings) -> None:
        await message.answer(await balance_text(session, user, settings), reply_markup=keyboards.topup_button())

    @router.callback_query(F.data == "balance")
    async def cb_balance(callback: CallbackQuery, session: AsyncSession, user: User, settings: Settings) -> None:
        await callback.answer()
        await callback.message.answer(await balance_text(session, user, settings),
                                      reply_markup=keyboards.topup_button())

    @router.message(Command("history"))
    async def cmd_history(message: Message, session: AsyncSession, user: User) -> None:
        items = await jobs.user_jobs(session, user.id, 10)
        if not items:
            await message.answer(texts.HISTORY_EMPTY, reply_markup=keyboards.main_menu())
            return
        lines = [texts.HISTORY_TITLE] + [f"• {job_label(j)}: {texts.STATUS_NAMES[j.status.value]}" for j in items]
        resend = [(j.id, job_label(j)) for j in items if j.status == JobStatus.done and j.tg_file_id]
        await message.answer("\n".join(lines), reply_markup=keyboards.history(resend) if resend else None)

    @router.callback_query(F.data.startswith("resend:"))
    async def cb_resend(callback: CallbackQuery, session: AsyncSession, user: User) -> None:
        """Повторная отправка по сохранённому file_id: без генерации и без списания."""
        job = await session.get(Job, int(callback.data.split(":", 1)[1]))
        if job is None or job.user_id != user.id or job.status != JobStatus.done or not job.tg_file_id:
            await callback.answer(texts.RESEND_UNAVAILABLE, show_alert=True)
            return
        await callback.answer()
        try:
            await callback.bot.send_video(callback.message.chat.id, job.tg_file_id)
        except Exception:  # если ушло документом, file_id подходит только для send_document
            await callback.bot.send_document(callback.message.chat.id, job.tg_file_id)

    return router
