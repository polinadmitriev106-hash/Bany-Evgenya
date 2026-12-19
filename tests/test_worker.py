import json
from pathlib import Path

import httpx
import pytest
import respx

from app.bot import texts
from app.models import Aspect, Job, JobStatus, Template
from app.services import billing, jobs, webhook
from app.services.worker import JobWorker
from tests.conftest import FakeBot, make_jpeg


class FakeProvider:
    name = "demo"

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.requests = []

    async def render(self, req):
        self.requests.append(req)
        assert all(Path(p).exists() for p in req.photos)  # фото уже скачаны и очищены
        if self.fail:
            raise RuntimeError(f"render failed, token={req.watermark}")
        req.result_path.parent.mkdir(parents=True, exist_ok=True)
        req.result_path.write_bytes(b"fake-mp4")
        return req.result_path


async def make_job(session, user, settings, provider="demo", post="Пост #баня"):
    job = await jobs.create_job(session, user, jobs.NewJob(Template.banya_portfolio, Aspect.vertical, provider,
                                                           ["file-a", "file-b"], "Подпись", post), settings)
    job.status_chat_id, job.status_message_id = user.tg_id, 77
    await session.commit()
    return job


@respx.mock
async def test_success(session_factory, session, user, settings):
    settings.WEBHOOK_URL = "https://hooks.example/n8n"
    settings.WEBHOOK_SECRET = "whsec"
    hook = respx.post("https://hooks.example/n8n").mock(return_value=httpx.Response(200))
    job = await make_job(session, user, settings)
    bot, prov = FakeBot(), FakeProvider()
    worker = JobWorker(bot, settings, session_factory, providers={"demo": prov})
    await worker.process(job.id)

    async with session_factory() as s:
        done = await s.get(Job, job.id)
        assert done.status == JobStatus.done
        assert done.tg_file_id.startswith("video-")
        assert all(p.path is None for p in done.photos)
    assert len(bot.named("send_video")) == 1
    assert prov.requests[0].watermark == settings.WATERMARK_TEXT  # бесплатный ролик
    folder = settings.jobs_dir / job.uuid
    assert not (folder / "photos").exists() and (folder / "result.mp4").exists()
    assert any(m["text"] == "Пост #баня" for m in bot.named("send_message"))
    assert [e["text"] for e in bot.named("edit_message_text")] == [texts.JOB_PROCESSING, texts.JOB_DONE]
    body = json.loads(hook.calls[0].request.content)
    assert body["event"] == "job.done" and "tg_id" not in body


async def test_failure_refunds_once(session_factory, session, user, settings):
    settings.BOT_TOKEN = "42:SECRET-in-error"
    job = await make_job(session, user, settings)
    bot = FakeBot()
    worker = JobWorker(bot, settings, session_factory, providers={"demo": FakeProvider(fail=True)})
    settings.WATERMARK_TEXT = settings.BOT_TOKEN  # секрет попадёт в текст исключения
    await worker.process(job.id)
    await worker.process(job.id)  # повторный вызов ничего не делает

    async with session_factory() as s:
        failed = await s.get(Job, job.id)
        assert failed.status == JobStatus.failed and failed.refunded
        assert "SECRET" not in failed.error
        u = await s.get(type(user), user.id)
        assert (u.free_left, u.credits) == (3, 0)
        assert await billing.tx_totals(s, u.id) == (3, 0)
    assert bot.named("edit_message_text")[-1]["text"] == texts.JOB_FAILED
    assert not (settings.jobs_dir / job.uuid / "photos").exists()


async def test_recover(session_factory, session, user, settings):
    await billing.admin_grant(session, user, 10)
    await session.commit()
    stuck = await make_job(session, user, settings, provider="replicate")
    stuck.status = JobStatus.processing
    await session.commit()
    waiting = await make_job(session, user, settings)
    bot = FakeBot()
    worker = JobWorker(bot, settings, session_factory)
    await worker.recover()
    async with session_factory() as s:
        assert (await s.get(Job, stuck.id)).status == JobStatus.failed
        u = await s.get(type(user), user.id)
        assert u.credits == 10  # ИИ-ролик вернули
    assert worker.queue.get_nowait() == waiting.id


async def test_big_video_sent_as_document(session_factory, session, user, settings, monkeypatch):
    from app.services import worker as worker_mod

    monkeypatch.setattr(worker_mod, "VIDEO_LIMIT", 3)
    job = await make_job(session, user, settings, post=None)
    bot = FakeBot()
    await JobWorker(bot, settings, session_factory, providers={"demo": FakeProvider()}).process(job.id)
    assert bot.named("send_document") and not bot.named("send_video")


@respx.mock
async def test_webhook_signature_and_errors(settings):
    assert await webhook.send_event(settings, "job.done", {"job_id": "x"}) is False  # URL пуст: запросов нет
    settings.WEBHOOK_URL, settings.WEBHOOK_SECRET = "https://hooks.example/a", "s3cret"
    route = respx.post("https://hooks.example/a").mock(return_value=httpx.Response(200))
    assert await webhook.send_event(settings, "payment.paid", {"payment_id": 1, "credits": 5}) is True
    req = route.calls[0].request
    assert req.headers["X-Signature"] == webhook.sign("s3cret", req.content)
    route.mock(return_value=httpx.Response(500))
    assert await webhook.send_event(settings, "payment.paid", {"payment_id": 1}) is False


async def test_jobs_rules(session, user, settings, monkeypatch):
    from datetime import timedelta

    from app.timeutil import utcnow

    job = await make_job(session, user, settings)
    assert await jobs.user_has_active_job(session, user.id)
    assert not await jobs.can_start(session, user.id)
    job.created_at = utcnow() - timedelta(seconds=25)
    await session.commit()
    assert await jobs.can_start(session, user.id)
    assert await jobs.get_queue_position(session, job) == 1
    from app.services import users

    other, _ = await users.get_or_create(session, 777, None, None, settings)
    job2 = await make_job(session, other, settings)
    assert await jobs.get_queue_position(session, job2) == 2
    await jobs.mark_done(session, job)
    assert not await jobs.user_has_active_job(session, user.id)
    assert await jobs.get_queue_position(session, job2) == 1


@pytest.mark.ffmpeg
async def test_real_demo_pipeline(session_factory, session, user, settings, monkeypatch):
    """Весь путь на настоящем ffmpeg: скачать фото, очистить, смонтировать, отправить."""
    from app.video import base

    monkeypatch.setitem(base.SIZES, "9:16", (270, 480))  # маленький кадр, чтобы тест шёл быстро
    settings.PHOTO_SECONDS, settings.END_CARD_TEXT = 1.5, "Пишите в директ"
    job = await make_job(session, user, settings)
    bot = FakeBot(photo_bytes=make_jpeg((640, 480)))
    await JobWorker(bot, settings, session_factory).process(job.id)
    async with session_factory() as s:
        done = await s.get(Job, job.id)
        assert done.status == JobStatus.done, done.error
        assert done.duration_sec == pytest.approx(3 * 1.5 - 2 * 0.6)
        assert Path(done.result_path).stat().st_size > 1000
