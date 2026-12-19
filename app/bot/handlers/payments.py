"""Пополнение баланса через Telegram Payments (тестовый режим)."""

import logging
import uuid

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message, PreCheckoutQuery
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import keyboards, texts
from app.bot.payments import build_invoice, validate_payment
from app.config import Settings, get_package
from app.models import Payment, User
from app.services import billing, users, webhook

log = logging.getLogger(__name__)


async def show_topup(message: Message, settings: Settings) -> None:
    if not settings.payments_enabled:
        await message.answer(texts.PAYMENTS_OFF)
        return
    await message.answer(texts.TOPUP.format(ai=settings.COST_AI), reply_markup=keyboards.packages())


async def _payment_by_payload(session: AsyncSession, payload: str) -> Payment | None:
    return await session.scalar(select(Payment).where(Payment.invoice_payload == payload))


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="payments")

    @router.message(Command("topup"))
    async def cmd_topup(message: Message, settings: Settings) -> None:
        await show_topup(message, settings)

    @router.callback_query(F.data == "topup")
    async def cb_topup(callback: CallbackQuery, settings: Settings) -> None:
        await callback.answer()
        await show_topup(callback.message, settings)

    @router.callback_query(F.data.startswith("pay:"))
    async def cb_pay(callback: CallbackQuery, user: User, session: AsyncSession, settings: Settings) -> None:
        package = get_package(callback.data.split(":", 1)[1])
        await callback.answer()
        if package is None or not settings.payments_enabled:
            await callback.message.answer(texts.PAYMENTS_OFF)
            return
        payload = str(uuid.uuid4())
        session.add(Payment(user_id=user.id, package_code=package.code, credits=package.credits,
                            amount=package.amount_kopecks, currency="RUB", invoice_payload=payload))
        await session.commit()
        await callback.bot.send_invoice(chat_id=callback.message.chat.id, **build_invoice(package, payload, settings))

    @router.pre_checkout_query()
    async def on_pre_checkout(query: PreCheckoutQuery, session: AsyncSession) -> None:
        """Telegram ждёт ответ не дольше 10 секунд, поэтому только быстрые проверки."""
        payment = await _payment_by_payload(session, query.invoice_payload)
        owner = await users.get_by_tg(session, query.from_user.id)
        ok = (validate_payment(payment, query.total_amount, query.currency)
              and owner is not None and owner.id == payment.user_id and not owner.is_banned)
        if ok:
            await query.answer(ok=True)
        else:
            await query.answer(ok=False, error_message=texts.PRECHECK_ERROR)

    @router.message(F.successful_payment)
    async def on_successful_payment(message: Message, session: AsyncSession, user: User, settings: Settings) -> None:
        sp = message.successful_payment
        payment = await _payment_by_payload(session, sp.invoice_payload)
        if payment is None or payment.user_id != user.id or payment.amount != sp.total_amount \
                or payment.currency != sp.currency:
            log.warning("Оплата не совпала с заказом, нужна ручная проверка (payment_id=%s)",
                        payment.id if payment else None)
            await message.answer(texts.PRECHECK_ERROR)
            return
        credited = await billing.credit_payment(session, payment, sp.telegram_payment_charge_id,
                                                sp.provider_payment_charge_id)
        await session.commit()
        if not credited:
            await message.answer(texts.PAYMENT_DUPLICATE)
            return
        await message.answer(texts.PAYMENT_OK.format(credits=payment.credits, balance=texts.credits_word(user.credits)))
        await webhook.send_event(settings, "payment.paid", {
            "payment_id": payment.id, "template": None, "aspect": None, "provider": None, "credits": payment.credits,
        })

    return router
