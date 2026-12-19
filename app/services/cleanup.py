"""Автоочистка старых роликов и удаление данных пользователя по /delete_me."""

import logging
import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import Job, JobStatus, Lead, LoginToken, User
from app.timeutil import utcnow

log = logging.getLogger(__name__)


def job_dir(settings: Settings, job_uuid: str) -> Path:
    return settings.jobs_dir / job_uuid


def remove_job_files(settings: Settings, job: Job) -> None:
    shutil.rmtree(job_dir(settings, job.uuid), ignore_errors=True)
    job.result_path = None
    for photo in job.photos:
        photo.path = None


async def cleanup_expired(session: AsyncSession, settings: Settings) -> int:
    """Удаляет файлы задач старше MEDIA_TTL_DAYS, ставит им статус expired."""
    border = utcnow() - timedelta(days=settings.MEDIA_TTL_DAYS)
    old = await session.scalars(
        select(Job).where(Job.status.in_((JobStatus.done, JobStatus.failed)), Job.created_at < border)
    )
    count = 0
    for job in old:
        remove_job_files(settings, job)
        job.status = JobStatus.expired
        count += 1
    await session.commit()
    if count:
        log.info("Автоочистка: удалено файлов задач: %s", count)
    return count


async def delete_user_data(session: AsyncSession, user: User, settings: Settings) -> int:
    """Удаляет файлы и тексты пользователя. Оплаты и операции баланса остаются для учёта."""
    jobs = list(await session.scalars(select(Job).where(Job.user_id == user.id)))
    for job in jobs:
        remove_job_files(settings, job)
        job.caption_title = None
        job.post_text = None
        job.tg_file_id = None
        if job.status == JobStatus.done:
            job.status = JobStatus.expired
    user.username = None
    user.first_name = None
    user.deleted_at = utcnow()
    await session.execute(delete(LoginToken).where(LoginToken.user_id == user.id))
    # заявки, оставленные из бота, тоже удаляем: в них имя и телефон
    await session.execute(delete(Lead).where(Lead.tg_id == user.tg_id))
    await session.commit()
    return len(jobs)
