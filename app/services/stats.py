"""Статистика для админки (в боте и на сайте)."""

from datetime import datetime, time

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job, JobStatus, Lead, LeadStatus, Payment, PaymentStatus, User
from app.timeutil import utcnow


async def collect(session: AsyncSession) -> dict:
    today_start = datetime.combine(utcnow().date(), time.min)
    count = func.count(Job.id)
    revenue_kop = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == PaymentStatus.paid)
    )
    return {
        "users": await session.scalar(select(func.count(User.id))) or 0,
        "today": await session.scalar(select(count).where(Job.created_at >= today_start)) or 0,
        "total": await session.scalar(select(count)) or 0,
        "failed": await session.scalar(select(count).where(Job.status == JobStatus.failed)) or 0,
        "revenue": int(revenue_kop or 0) // 100,
        "leads": await session.scalar(
            select(func.count(Lead.id)).where(Lead.status == LeadStatus.new)
        ) or 0,
    }
