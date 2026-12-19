"""Заявки на замер: с формы на сайте и из бота.

Заявка сначала сохраняется в базу и только потом уходит в Telegram: если бот не запущен
или токен не задан, заявка не теряется — её видно в админке.
"""

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import make_bot
from app.config import Settings
from app.models import Lead, LeadStatus
from app.timeutil import utcnow

log = logging.getLogger(__name__)

MAX_NAME = 80
MAX_PHONE = 25
MAX_COMMENT = 1000
DEDUP_MINUTES = 5  # столько не создаём вторую заявку с тем же телефоном


def clean(value: str | None, limit: int) -> str:
    """Убираем управляющие символы и лишние пробелы, обрезаем по длине."""
    text = " ".join((value or "").split())
    text = "".join(ch for ch in text if ch.isprintable())
    return text[:limit]


def digits(phone: str) -> str:
    return "".join(ch for ch in phone if ch.isdigit())


def normalize(phone: str) -> str:
    """Цифры номера в одном виде, чтобы «+7 912…», «8 912…» и «8912…» считались одним.

    Сравнение по цифрам как есть не хватает: у «+7…» код страны 7, у «8…» — 8.
    Поэтому российский номер приводим к виду «7XXXXXXXXXX».
    """
    d = digits(phone)
    if len(d) == 11 and d.startswith("8"):
        return "7" + d[1:]
    if len(d) == 10:
        return "7" + d
    return d


def validate(name: str, phone: str, comment: str) -> tuple[dict | None, str | None]:
    """Возвращает (данные, ошибка). Ровно одно из двух не None."""
    name = clean(name, MAX_NAME)
    phone = clean(phone, MAX_PHONE)
    comment = clean(comment, MAX_COMMENT)
    if len(name) < 2:
        return None, "Напишите, пожалуйста, как вас зовут."
    if not 10 <= len(digits(phone)) <= 15:
        return None, "Проверьте номер телефона: нужно не меньше 10 цифр."
    return {"name": name, "phone": phone, "comment": comment or None}, None


async def create(session: AsyncSession, settings: Settings, *, name: str, phone: str,
                 comment: str | None = None, source: str = "site", tg_id: int | None = None) -> tuple[Lead, bool]:
    """Создаёт заявку и пытается уведомить админов. Возвращает (заявка, отправлено ли уведомление)."""
    border = utcnow() - timedelta(minutes=DEDUP_MINUTES)
    recent_leads = await session.scalars(
        select(Lead).where(Lead.created_at > border).order_by(Lead.id.desc())
    )
    want = normalize(phone)
    for recent in recent_leads:
        # человек нажал кнопку дважды, обновил страницу или написал номер иначе
        # («8…» вместо «+7…») — вторую заявку не плодим
        if normalize(recent.phone) == want:
            return recent, recent.notified

    lead = Lead(name=name, phone=phone, comment=comment, source=source, tg_id=tg_id)
    session.add(lead)
    await session.commit()
    await session.refresh(lead)

    lead.notified, lead.notify_error = await notify(settings, lead)
    await session.commit()
    return lead, lead.notified


async def notify(settings: Settings, lead: Lead) -> tuple[bool, str | None]:
    """Шлёт заявку админам в Telegram. Возвращает (доставлено, текст ошибки)."""
    if not settings.BOT_TOKEN:
        return False, "BOT_TOKEN не задан"
    chat_ids = sorted(settings.lead_ids)
    if not chat_ids:
        return False, "не задан LEADS_TG_IDS или ADMIN_TG_IDS"

    # тот же бот, что и основной: с прокси, иначе при VPN уведомление падает в таймаут
    bot = make_bot(settings)
    text = render_lead(lead)
    ok, last_error = 0, None
    try:
        for chat_id in chat_ids:
            try:
                await bot.send_message(chat_id, text)
                ok += 1
            except Exception as exc:
                last_error = f"{chat_id}: {type(exc).__name__}"
                log.warning("Заявка #%s: не доставлена в %s (%s)", lead.id, chat_id, type(exc).__name__)
    finally:
        await bot.session.close()
    return (ok > 0), (None if ok else (last_error or "не отправлено"))


def render_lead(lead: Lead) -> str:
    """Текст уведомления о заявке."""
    where = "с сайта" if lead.source == "site" else "из бота"
    lines = [
        "🔔 Новая заявка на замер",
        "",
        f"Заявка №{lead.id}, {where}",
        f"Имя: {lead.name}",
        f"Телефон: {lead.phone}",
    ]
    if lead.comment:
        lines += ["", f"Про баню: {lead.comment}"]
    lines += ["", f"Позвонить: {lead.phone}"]
    return "\n".join(lines)


async def mark(session: AsyncSession, lead_id: int, status: LeadStatus) -> Lead | None:
    lead = await session.get(Lead, lead_id)
    if lead is None:
        return None
    lead.status = status
    await session.commit()
    return lead
