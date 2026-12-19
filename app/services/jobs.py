"""Задачи на генерацию роликов: создание, статусы, очередь, восстановление после рестарта."""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import Aspect, Job, JobPhoto, JobStatus, Template, User
from app.services import billing
from app.timeutil import utcnow

ANTISPAM_SECONDS = 20
ACTIVE = (JobStatus.queued, JobStatus.processing)


@dataclass
class NewJob:
    """Что пользователь выбрал в боте."""

    template: Template
    aspect: Aspect
    provider: str
    photo_file_ids: list[str]
    caption_title: str | None = None
    post_text: str | None = None


async def user_has_active_job(session: AsyncSession, user_id: int) -> bool:
    found = await session.scalar(
        select(Job.id).where(Job.user_id == user_id, Job.status.in_(ACTIVE)).limit(1)
    )
    return found is not None


async def can_start(session: AsyncSession, user_id: int) -> bool:
    """Антиспам: запускать ролик не чаще раза в 20 секунд."""
    last = await session.scalar(select(func.max(Job.created_at)).where(Job.user_id == user_id))
    return last is None or utcnow() - last >= timedelta(seconds=ANTISPAM_SECONDS)


async def create_job(session: AsyncSession, user: User, data: NewJob, settings: Settings) -> Job:
    """Создаёт задачу и списывает оплату в одной транзакции. Нет денег: InsufficientFunds."""
    free, credits = billing.quote_cost(data.provider, user, settings)
    job = Job(
        uuid=str(uuid.uuid4()), user_id=user.id, status=JobStatus.queued,
        template=data.template, aspect=data.aspect, provider=data.provider,
        caption_title=data.caption_title, post_text=data.post_text,
        photo_count=len(data.photo_file_ids), cost_free=free, cost_credits=credits,
        watermark=free > 0,  # водяной знак только на бесплатных роликах
        photos=[JobPhoto(position=i, tg_file_id=fid) for i, fid in enumerate(data.photo_file_ids)],
    )
    session.add(job)
    await session.flush()
    try:
        await billing.charge_for_job(session, job)
    except billing.InsufficientFunds:
        await session.rollback()
        raise
    await session.commit()
    return job


async def get_job(session: AsyncSession, job_id: int) -> Job | None:
    return await session.get(Job, job_id)


async def get_queue_position(session: AsyncSession, job: Job) -> int:
    """Какой по счёту ролик в очереди (1 = следующий или уже монтируется)."""
    ahead = await session.scalar(
        select(func.count(Job.id)).where(Job.status.in_(ACTIVE), Job.id < job.id)
    )
    return int(ahead or 0) + 1


async def mark_processing(session: AsyncSession, job: Job) -> None:
    job.status = JobStatus.processing
    job.started_at = utcnow()
    await session.commit()


async def mark_done(session: AsyncSession, job: Job) -> None:
    job.status = JobStatus.done
    job.finished_at = utcnow()
    await session.commit()


async def mark_failed(session: AsyncSession, job: Job, error: str) -> bool:
    """Помечает задачу упавшей и возвращает списание. True, если возврат был сейчас."""
    job.status = JobStatus.failed
    job.error = error[:500]
    job.finished_at = utcnow()
    refunded = await billing.refund_job(session, job)
    await session.commit()
    return refunded


async def recover_jobs(session: AsyncSession) -> tuple[list[Job], list[int]]:
    """После рестарта: processing -> failed с возвратом, queued -> снова в очередь."""
    stuck = list(await session.scalars(select(Job).where(Job.status == JobStatus.processing)))
    for job in stuck:
        await mark_failed(session, job, "Процесс перезапустился во время монтажа")
    queued = list(await session.scalars(
        select(Job.id).where(Job.status == JobStatus.queued).order_by(Job.id)
    ))
    return stuck, queued


async def user_jobs(session: AsyncSession, user_id: int, limit: int = 10) -> list[Job]:
    rows = await session.scalars(
        select(Job).where(Job.user_id == user_id).order_by(Job.id.desc()).limit(limit)
    )
    return list(rows)
