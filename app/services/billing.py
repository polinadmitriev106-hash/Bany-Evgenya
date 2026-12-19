"""Баланс пользователя: бесплатные ролики и кредиты.

Главное правило: бесплатные ролики тратятся только на demo, ИИ-ролик всегда стоит кредиты.
Каждое изменение баланса пишется строкой в balance_tx в той же транзакции.
Функции здесь НЕ делают commit: его делает вызывающий код.
"""

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import BalanceTx, Job, Payment, PaymentStatus, TxReason, User
from app.timeutil import utcnow


class InsufficientFunds(Exception):
    """Не хватает бесплатных роликов или кредитов."""


def is_ai_provider(provider: str) -> bool:
    return provider != "demo"


def quote_cost(provider: str, user: User, settings: Settings) -> tuple[int, int]:
    """Сколько спишется: (бесплатных роликов, кредитов)."""
    if is_ai_provider(provider):
        return 0, settings.COST_AI  # ИИ-ролик: только кредиты
    if user.free_left > 0:
        return 1, 0  # сначала тратим бесплатный
    return 0, settings.COST_DEMO


def can_afford(provider: str, user: User, settings: Settings) -> bool:
    free, credits = quote_cost(provider, user, settings)
    return user.free_left >= free and user.credits >= credits


async def _change(session: AsyncSession, user_id: int, d_free: int, d_credits: int,
                  reason: TxReason, **tx_fields) -> None:
    """Атомарно меняет баланс. Для списания UPDATE сработает, только если денег хватает."""
    stmt = update(User).where(User.id == user_id)
    if d_free < 0:
        stmt = stmt.where(User.free_left >= -d_free)
    if d_credits < 0:
        stmt = stmt.where(User.credits >= -d_credits)
    stmt = stmt.values(free_left=User.free_left + d_free, credits=User.credits + d_credits)
    result = await session.execute(stmt.execution_options(synchronize_session=False))
    if result.rowcount == 0:
        raise InsufficientFunds()
    session.add(BalanceTx(user_id=user_id, delta_free=d_free, delta_credits=d_credits,
                          reason=reason, **tx_fields))
    # подтягиваем свежие значения в объект User, если он загружен в сессии
    user = await session.get(User, user_id)
    if user is not None:
        await session.refresh(user, ["free_left", "credits"])


async def grant_welcome(session: AsyncSession, user: User, settings: Settings) -> None:
    if settings.FREE_GENERATIONS > 0:
        await _change(session, user.id, settings.FREE_GENERATIONS, 0, TxReason.welcome)


async def charge_for_job(session: AsyncSession, job: Job) -> None:
    """Списывает job.cost_free и job.cost_credits. Нет денег: InsufficientFunds."""
    await _change(session, job.user_id, -job.cost_free, -job.cost_credits, TxReason.job, job_id=job.id)


async def refund_job(session: AsyncSession, job: Job) -> bool:
    """Возвращает ровно то, что списали за задачу. Второй раз ничего не делает."""
    result = await session.execute(
        update(Job).where(Job.id == job.id, Job.refunded.is_(False)).values(refunded=True)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 0:
        return False
    job.refunded = True
    if job.cost_free or job.cost_credits:
        await _change(session, job.user_id, job.cost_free, job.cost_credits, TxReason.refund, job_id=job.id)
    return True


async def credit_payment(session: AsyncSession, payment: Payment, telegram_charge_id: str,
                         provider_charge_id: str | None) -> bool:
    """Начисляет кредиты за оплату. Повтор с тем же charge_id ничего не начисляет."""
    dup = await session.scalar(select(Payment.id).where(Payment.telegram_charge_id == telegram_charge_id))
    if dup is not None:
        return False
    result = await session.execute(
        update(Payment)
        .where(Payment.id == payment.id, Payment.status == PaymentStatus.pending)
        .values(status=PaymentStatus.paid, telegram_charge_id=telegram_charge_id,
                provider_charge_id=provider_charge_id, paid_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 0:
        return False
    await session.refresh(payment)
    await _change(session, payment.user_id, 0, payment.credits, TxReason.payment, payment_id=payment.id)
    return True


async def admin_grant(session: AsyncSession, user: User, credits: int, comment: str | None = None) -> None:
    await _change(session, user.id, 0, credits, TxReason.admin_grant, comment=comment)


async def tx_totals(session: AsyncSession, user_id: int) -> tuple[int, int]:
    """Сумма всех операций пользователя (для проверки, что баланс сходится)."""
    row = (await session.execute(
        select(func.coalesce(func.sum(BalanceTx.delta_free), 0),
               func.coalesce(func.sum(BalanceTx.delta_credits), 0)).where(BalanceTx.user_id == user_id)
    )).one()
    return int(row[0]), int(row[1])


async def last_transactions(session: AsyncSession, user_id: int, limit: int = 5) -> list[BalanceTx]:
    rows = await session.scalars(
        select(BalanceTx).where(BalanceTx.user_id == user_id).order_by(BalanceTx.id.desc()).limit(limit)
    )
    return list(rows)
