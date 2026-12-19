import pytest

from app.models import Aspect, Payment, Template
from app.services import billing, jobs


def new_job(provider="demo", n=2):
    return jobs.NewJob(Template.simple, Aspect.vertical, provider, [f"f{i}" for i in range(n)])


async def assert_invariant(session, user):
    await session.refresh(user)
    assert await billing.tx_totals(session, user.id) == (user.free_left, user.credits)


async def test_welcome_gives_free(session, user, settings):
    assert user.free_left == settings.FREE_GENERATIONS == 3
    assert user.credits == 0
    await assert_invariant(session, user)


async def test_demo_spends_free_first_then_credits(session, user, settings):
    await billing.admin_grant(session, user, 2)
    await session.commit()
    for _ in range(3):
        job = await jobs.create_job(session, user, new_job(), settings)
        assert (job.cost_free, job.cost_credits) == (1, 0)
        assert job.watermark is True
    job = await jobs.create_job(session, user, new_job(), settings)
    assert (job.cost_free, job.cost_credits) == (0, settings.COST_DEMO)
    assert job.watermark is False  # оплачен кредитами: без водяного знака
    await session.refresh(user)
    assert (user.free_left, user.credits) == (0, 1)
    await assert_invariant(session, user)


async def test_insufficient_funds_keeps_balance(session, user, settings):
    with pytest.raises(billing.InsufficientFunds):
        await jobs.create_job(session, user, new_job("replicate"), settings)
    await session.refresh(user)
    assert (user.free_left, user.credits) == (3, 0)
    await assert_invariant(session, user)


def test_quote_cost_rule(user, settings):
    """Главное правило: бесплатные только на demo, ИИ-ролик всегда стоит кредиты."""
    assert billing.quote_cost("demo", user, settings) == (1, 0)
    assert billing.quote_cost("replicate", user, settings) == (0, settings.COST_AI)
    user.free_left = 0
    assert billing.quote_cost("demo", user, settings) == (0, settings.COST_DEMO)


async def test_refund_exactly_once(session, user, settings):
    await billing.admin_grant(session, user, 10)
    await session.commit()
    job = await jobs.create_job(session, user, new_job("replicate"), settings)
    await session.refresh(user)
    assert user.credits == 5 and user.free_left == 3
    assert await billing.refund_job(session, job) is True
    assert await billing.refund_job(session, job) is False
    await session.commit()
    await session.refresh(user)
    assert (user.free_left, user.credits) == (3, 10)
    await assert_invariant(session, user)


async def test_refund_returns_free_and_credits_separately(session, user, settings):
    job = await jobs.create_job(session, user, new_job(), settings)
    await jobs.mark_failed(session, job, "boom")
    await session.refresh(user)
    assert (user.free_left, user.credits) == (3, 0)


async def test_credit_payment_idempotent(session, user):
    payment = Payment(user_id=user.id, package_code="p5", credits=5, amount=14900, invoice_payload="pl-1")
    session.add(payment)
    await session.commit()
    assert await billing.credit_payment(session, payment, "charge-1", "prov-1") is True
    await session.commit()
    assert await billing.credit_payment(session, payment, "charge-1", "prov-1") is False
    await session.refresh(user)
    assert user.credits == 5
    await assert_invariant(session, user)


async def test_invariant_after_series(session, user, settings):
    await billing.admin_grant(session, user, 7)
    await session.commit()
    j1 = await jobs.create_job(session, user, new_job(), settings)
    await jobs.create_job(session, user, new_job("replicate"), settings)
    await jobs.mark_failed(session, j1, "err")
    await billing.admin_grant(session, user, -1)
    await session.commit()
    await assert_invariant(session, user)
