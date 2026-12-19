"""Команды администратора: /grant, /stats, /ban, /unban (только для ADMIN_TG_IDS)."""

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject, Filter
from aiogram.types import Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import texts
from app.config import Settings
from app.models import Lead
from app.services import billing, stats, users

log = logging.getLogger(__name__)


class IsAdmin(Filter):
    async def __call__(self, message: Message, settings: Settings) -> bool:
        return bool(message.from_user and message.from_user.id in settings.admin_ids)


async def _set_ban(message: Message, command: CommandObject, session: AsyncSession, banned: bool) -> None:
    arg = (command.args or "").strip()
    target = await users.get_by_tg(session, int(arg)) if arg.isdigit() else None
    if target is None:
        await message.answer(texts.ADMIN_USER_NOT_FOUND)
        return
    target.is_banned = banned
    await session.commit()
    await message.answer(texts.ADMIN_BAN_OK.format(tg_id=target.tg_id, state="забанен" if banned else "разбанен"))


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="admin")
    router.message.filter(IsAdmin())

    @router.message(Command("grant"))
    async def cmd_grant(message: Message, command: CommandObject, session: AsyncSession) -> None:
        parts = (command.args or "").split()
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].lstrip("-").isdigit():
            await message.answer(texts.ADMIN_GRANT_USAGE)
            return
        target = await users.get_by_tg(session, int(parts[0]))
        if target is None:
            await message.answer(texts.ADMIN_USER_NOT_FOUND)
            return
        amount = int(parts[1])
        try:
            await billing.admin_grant(session, target, amount, comment=f"admin {message.from_user.id}")
        except billing.InsufficientFunds:
            await message.answer("Нельзя списать больше, чем есть на балансе.")
            return
        await session.commit()
        await message.answer(texts.ADMIN_GRANT_OK.format(credits=amount, tg_id=target.tg_id,
                                                          balance=texts.credits_word(target.credits)))
        if amount > 0:
            try:
                await message.bot.send_message(target.tg_id, texts.ADMIN_GRANTED_USER.format(credits=amount))
            except Exception:
                log.info("Не удалось уведомить пользователя о начислении")

    @router.message(Command("leads"))
    async def cmd_leads(message: Message, command: CommandObject, session: AsyncSession) -> None:
        """Последние заявки с сайта и из бота: /leads [сколько]."""
        arg = (command.args or "").strip()
        limit = int(arg) if arg.isdigit() else 10
        limit = max(1, min(limit, 50))
        rows = list(await session.scalars(select(Lead).order_by(Lead.id.desc()).limit(limit)))
        if not rows:
            await message.answer(texts.ADMIN_LEADS_EMPTY)
            return
        lines = [texts.ADMIN_LEADS_TITLE, ""]
        for lead in rows:
            mark = {"new": "🆕", "contacted": "📞", "done": "✅", "spam": "🚫"}.get(lead.status.value, "")
            where = "сайт" if lead.source == "site" else "бот"
            lines.append(f"{mark} №{lead.id} · {lead.name} · {lead.phone} · {where}")
            if lead.comment:
                lines.append(f"    про баню: {lead.comment}")
        await message.answer("\n".join(lines))

    @router.message(Command("stats"))
    async def cmd_stats(message: Message, session: AsyncSession) -> None:
        await message.answer(texts.ADMIN_STATS.format(**await stats.collect(session)))

    @router.message(Command("ban"))
    async def cmd_ban(message: Message, command: CommandObject, session: AsyncSession) -> None:
        await _set_ban(message, command, session, True)

    @router.message(Command("unban"))
    async def cmd_unban(message: Message, command: CommandObject, session: AsyncSession) -> None:
        await _set_ban(message, command, session, False)

    return router
