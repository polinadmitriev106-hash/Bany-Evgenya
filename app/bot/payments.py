"""Параметры счёта Telegram Payments и сверка оплаты."""

from aiogram.types import LabeledPrice

from app.bot import texts
from app.config import Package, Settings
from app.models import Payment

CURRENCY = "RUB"


def build_invoice(package: Package, payload: str, settings: Settings) -> dict:
    """Аргументы для bot.send_invoice (сумма в копейках)."""
    return {
        "title": package.title,
        "description": texts.INVOICE_DESCRIPTION.format(credits=package.credits),
        "payload": payload,
        "currency": CURRENCY,
        "prices": [LabeledPrice(label=package.title, amount=package.amount_kopecks)],
        "provider_token": settings.PAYMENT_PROVIDER_TOKEN,
        "start_parameter": "topup",
    }


def validate_payment(payment: Payment | None, total_amount: int, currency: str) -> bool:
    """Платёж известен, ещё не оплачен, сумма и валюта совпадают с пакетом."""
    return (
        payment is not None
        and payment.status.value == "pending"
        and payment.amount == total_amount
        and payment.currency == currency
    )
