from aiogram.methods import AnswerPreCheckoutQuery, SendInvoice
from sqlalchemy import select

from app.bot.payments import build_invoice, validate_payment
from app.config import PACKAGES
from app.models import BalanceTx, Payment, PaymentStatus, TxReason
from app.services import billing
from tests import tg


def test_build_invoice(settings):
    inv = build_invoice(PACKAGES[0], "payload-1", settings)
    assert inv["currency"] == "RUB"
    assert inv["prices"][0].amount == PACKAGES[0].price_rub * 100
    assert inv["provider_token"] == settings.PAYMENT_PROVIDER_TOKEN
    assert inv["payload"] == "payload-1"


def test_validate_payment():
    p = Payment(amount=14900, currency="RUB", status=PaymentStatus.pending)
    assert validate_payment(p, 14900, "RUB")
    assert not validate_payment(p, 100, "RUB")
    assert not validate_payment(p, 14900, "USD")
    assert not validate_payment(None, 14900, "RUB")
    p.status = PaymentStatus.paid
    assert not validate_payment(p, 14900, "RUB")


async def buy(env, session_factory):
    _, feed, rec, _ = env
    await feed(tg.message(text="/start"))
    await feed(tg.callback("pay:p5"))
    invoice = rec.of(SendInvoice)[-1]
    async with session_factory() as s:
        payment = await s.scalar(select(Payment).where(Payment.invoice_payload == invoice.payload))
    return invoice, payment


async def test_pre_checkout_checks(env, session_factory):
    _, feed, rec, _ = env
    invoice, payment = await buy(env, session_factory)
    assert payment.status == PaymentStatus.pending and payment.amount == 14900
    await feed(tg.pre_checkout(invoice.payload, 14900))
    assert rec.of(AnswerPreCheckoutQuery)[-1].ok is True
    for bad in (tg.pre_checkout("unknown", 14900), tg.pre_checkout(invoice.payload, 100),
                tg.pre_checkout(invoice.payload, 14900, currency="USD")):
        await feed(bad)
        assert rec.of(AnswerPreCheckoutQuery)[-1].ok is False


async def test_pre_checkout_rejects_banned(env, session_factory):
    _, feed, rec, _ = env
    invoice, payment = await buy(env, session_factory)
    async with session_factory() as s:
        p = await s.get(Payment, payment.id)
        from app.models import User

        u = await s.get(User, p.user_id)
        u.is_banned = True
        await s.commit()
    await feed(tg.pre_checkout(invoice.payload, 14900))
    assert rec.of(AnswerPreCheckoutQuery)[-1].ok is False


async def test_pre_checkout_rejects_paid(env, session_factory):
    _, feed, rec, _ = env
    invoice, _ = await buy(env, session_factory)
    await feed(tg.paid(invoice.payload, 14900, "ch-0"))
    await feed(tg.pre_checkout(invoice.payload, 14900))
    assert rec.of(AnswerPreCheckoutQuery)[-1].ok is False


async def test_successful_payment_credits_once(env, session_factory):
    _, feed, rec, _ = env
    invoice, payment = await buy(env, session_factory)
    await feed(tg.paid(invoice.payload, 14900, "charge-1"))
    await feed(tg.paid(invoice.payload, 14900, "charge-1"))  # повторная доставка
    async with session_factory() as s:
        p = await s.get(Payment, payment.id)
        assert p.status == PaymentStatus.paid and p.telegram_charge_id == "charge-1"
        assert p.provider_charge_id == "prov-charge-1"
        from app.models import User

        u = await s.get(User, p.user_id)
        assert u.credits == 5
        txs = list(await s.scalars(select(BalanceTx).where(BalanceTx.reason == TxReason.payment)))
        assert len(txs) == 1
        assert await billing.tx_totals(s, u.id) == (u.free_left, u.credits)
    assert any("Начислено 5 кредитов" in t for t in rec.texts())


async def test_payments_off(env, settings):
    settings.PAYMENT_MODE = "off"
    _, feed, rec, _ = env
    await feed(tg.message(text="/topup"))
    assert "Оплата скоро появится" in rec.texts()[-1]
