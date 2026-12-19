from datetime import timedelta

from aiogram.methods import EditMessageText

from app.models import Aspect, Job, JobStatus, Payment, Template, User
from app.services import billing, cleanup, jobs
from app.timeutil import utcnow
from tests import tg


async def done_job(session, user, settings, age_days=0, post="пост"):
    job = await jobs.create_job(session, user, jobs.NewJob(Template.simple, Aspect.vertical, "demo", ["f"],
                                                           "Подпись", post), settings)
    folder = settings.jobs_dir / job.uuid
    folder.mkdir(parents=True)
    (folder / "result.mp4").write_bytes(b"x")
    job.result_path = str(folder / "result.mp4")
    job.status = JobStatus.done
    job.created_at = utcnow() - timedelta(days=age_days)
    await session.commit()
    return job


async def test_cleanup_old_only(session, user, settings):
    old = await done_job(session, user, settings, age_days=settings.MEDIA_TTL_DAYS + 1)
    fresh = await done_job(session, user, settings, age_days=1)
    assert await cleanup.cleanup_expired(session, settings) == 1
    await session.refresh(old)
    await session.refresh(fresh)
    assert old.status == JobStatus.expired and old.result_path is None
    assert not (settings.jobs_dir / old.uuid).exists()
    assert fresh.status == JobStatus.done and (settings.jobs_dir / fresh.uuid / "result.mp4").exists()


async def test_delete_me(env, session_factory, session, user, settings):
    job = await done_job(session, user, settings)
    session.add(Payment(user_id=user.id, package_code="p5", credits=5, amount=14900, invoice_payload="pp"))
    await session.commit()
    _, feed, rec, _ = env
    await feed(tg.callback("delme:yes"))
    assert rec.of(EditMessageText)[-1].text == "Готово, ваши данные удалены 🧹"
    async with session_factory() as s:
        u = await s.get(User, user.id)
        j = await s.get(Job, job.id)
        assert u.username is None and u.first_name is None and u.deleted_at is not None
        assert j.post_text is None and j.caption_title is None and j.result_path is None
        assert await s.get(Payment, 1) is not None
        assert await billing.tx_totals(s, u.id) == (u.free_left, u.credits)
    assert not (settings.jobs_dir / job.uuid).exists()
