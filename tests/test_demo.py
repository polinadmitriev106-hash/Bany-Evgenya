"""Демо-страница /demo (ролик без Telegram) и устойчивость сайта к неверному BOT_TOKEN."""

import asyncio
import logging
import os
import time

import httpx
import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramUnauthorizedError

from app import __main__ as entry
from app.services import demo
from app.web.main import create_app
from tests.conftest import RecordingSession, make_jpeg


@pytest.fixture
def demo_settings(settings):
    settings.DEMO_MODE = True
    settings.DEMO_MAX_PHOTOS = 5
    settings.MAX_PHOTO_MB = 1
    settings.PHOTO_SECONDS = 1.0
    settings.TRANSITION_SEC = 0.3
    settings.VIDEO_FPS = 10
    settings.END_CARD_TEXT = ""
    demo.JOBS.clear()
    return settings


async def make_client(settings):
    app = create_app(settings)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def photos(n: int, content: bytes | None = None) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("photos", (f"{i}.jpg", content or make_jpeg(), "image/jpeg")) for i in range(n)]


async def test_demo_hidden_without_demo_mode(settings, session_factory):
    settings.DEMO_MODE = False
    async with await make_client(settings) as c:
        assert (await c.get("/demo")).status_code == 404
        assert (await c.post("/demo", files=photos(1))).status_code == 404
        assert 'href="/demo"' not in (await c.get("/")).text


async def test_demo_link_on_landing(demo_settings, session_factory):
    async with await make_client(demo_settings) as c:
        assert 'href="/demo"' in (await c.get("/")).text
        r = await c.get("/demo")
        assert r.status_code == 200 and "Собрать ролик" in r.text and "До / После" in r.text


async def test_demo_rejects_bad_input(demo_settings, session_factory):
    data = {"template": "simple", "aspect": "1:1"}
    async with await make_client(demo_settings) as c:
        r = await c.post("/demo", data=data, files=photos(6))
        assert r.status_code == 400 and "не больше 5" in r.text
        r = await c.post("/demo", data=data, files=[("photos", ("x.jpg", b"not an image at all", "image/jpeg"))])
        assert r.status_code == 400 and "не похож на фото" in r.text
        big = os.urandom(1024 * 1024 + 10)
        r = await c.post("/demo", data=data, files=[("photos", ("big.jpg", big, "image/jpeg"))])
        assert r.status_code == 413
        r = await c.post("/demo", data={"template": "before_after", "aspect": "1:1"}, files=photos(3))
        assert r.status_code == 400 and "ровно 2" in r.text
        r = await c.post("/demo", data={"template": "hack", "aspect": "1:1"}, files=photos(1))
        assert r.status_code == 400
    assert not demo.JOBS
    assert not any(demo.demo_dir(demo_settings).glob("*/photos/*"))  # отклонённые фото не остаются


async def test_demo_unknown_job_is_404(demo_settings, session_factory):
    async with await make_client(demo_settings) as c:
        assert (await c.get("/demo/" + "0" * 32)).status_code == 404
        assert (await c.get("/demo/../../etc/passwd/video.mp4")).status_code == 404


async def test_demo_uses_bot_render_engine(demo_settings, session_factory, monkeypatch):
    """Монтаж идёт через того же video-провайдера, что и у бота (get_video_provider)."""
    calls = []

    class FakeProvider:
        async def render(self, req):
            calls.append(req)
            req.result_path.write_bytes(b"mp4")
            return req.result_path

    monkeypatch.setattr(demo, "get_video_provider", lambda settings, name: FakeProvider())
    async with await make_client(demo_settings) as c:
        r = await c.post("/demo", data={"template": "banya_portfolio", "aspect": "9:16", "caption": "Баня"},
                         files=photos(3))
        assert r.status_code == 303
        job_id = r.headers["location"].rsplit("/", 1)[-1]
        for _ in range(50):
            if demo.JOBS[job_id].status == "done":
                break
            await asyncio.sleep(0.02)
        assert demo.JOBS[job_id].status == "done"
        req = calls[0]
        assert len(req.photos) == 3 and req.template == "banya_portfolio" and req.caption == "Баня"
        assert req.watermark == demo_settings.WATERMARK_TEXT
        assert not (demo.demo_dir(demo_settings) / job_id / "photos").exists()  # исходники удалены
        r = await c.get(f"/demo/{job_id}/status")
        assert "Скачать mp4" in r.text and "hx-trigger" not in r.text
        assert (await c.get(f"/demo/{job_id}/video.mp4")).content == b"mp4"


@pytest.mark.ffmpeg
async def test_demo_real_render(demo_settings, session_factory):
    async with await make_client(demo_settings) as c:
        r = await c.post("/demo", data={"template": "simple", "aspect": "1:1"}, files=photos(2))
        assert r.status_code == 303
        job_id = r.headers["location"].rsplit("/", 1)[-1]
        page = await c.get(f"/demo/{job_id}")
        assert page.status_code == 200
        for _ in range(600):
            if demo.JOBS[job_id].status in ("done", "failed"):
                break
            await asyncio.sleep(0.1)
        assert demo.JOBS[job_id].status == "done", demo.JOBS[job_id].error
        r = await c.get(f"/demo/{job_id}/video.mp4")
        assert r.status_code == 200 and r.headers["content-type"] == "video/mp4" and len(r.content) > 1000


async def test_demo_cleanup_removes_old_files(demo_settings):
    folder = demo.demo_dir(demo_settings) / ("a" * 32)
    folder.mkdir(parents=True)
    (folder / "result.mp4").write_bytes(b"x")
    demo.JOBS[folder.name] = demo.DemoJob(id=folder.name, folder=folder, template="simple", aspect="1:1",
                                          status="done", created=time.time() - 2 * 3600)
    fresh = demo.demo_dir(demo_settings) / ("b" * 32)
    fresh.mkdir()
    old = time.time() - 2 * 3600
    os.utime(folder, (old, old))
    assert demo.cleanup(demo_settings) == 1
    assert not folder.exists() and fresh.exists() and folder.name not in demo.JOBS


# ===== Неверный BOT_TOKEN не роняет сайт =====

async def test_bad_token_format_logged_not_raised(settings, session_factory, caplog):
    settings.BOT_TOKEN = "not-a-token"
    with caplog.at_level(logging.ERROR):
        assert await entry.run_bot(settings, session_factory, None) == entry.BOT_FATAL
    assert "BOT_TOKEN записан неверно" in caplog.text and "Сайт продолжает работать" in caplog.text


class UnauthorizedSession(RecordingSession):
    async def make_request(self, bot, method, timeout=None):
        raise TelegramUnauthorizedError(method=method, message="Unauthorized")


async def test_rejected_token_logged_not_raised(settings, session_factory, caplog, monkeypatch):
    import app.bot as bot_pkg

    real = bot_pkg.create_bot_and_dispatcher

    def fake(s, factory, llm):
        _, dp, worker = real(s, factory, llm)
        return Bot(s.BOT_TOKEN, session=UnauthorizedSession()), dp, worker

    monkeypatch.setattr(bot_pkg, "create_bot_and_dispatcher", fake)
    from app.llm.mock import MockLLM

    with caplog.at_level(logging.ERROR):
        assert await entry.run_bot(settings, session_factory, MockLLM()) == entry.BOT_FATAL
    assert "Telegram не принял BOT_TOKEN" in caplog.text
    assert settings.BOT_TOKEN not in caplog.text


# ===== Бот перезапускается сам после сбоя сети =====

async def test_dispatcher_rebuilds_for_restart(settings, session_factory):
    """Пересборка диспетчера при перезапуске бота не должна падать.

    Раньше модульные роутеры цеплялись к диспетчеру один раз: вторая сборка давала
    RuntimeError «Router is already attached», и бот после первого же сбоя сети не вставал.
    """
    from app.bot import build_dispatcher
    from app.llm.mock import MockLLM
    from tests.conftest import FakeWorker

    first = build_dispatcher(settings, session_factory, MockLLM(), FakeWorker())
    second = build_dispatcher(settings, session_factory, MockLLM(), FakeWorker())
    assert first is not second


def test_retry_delay_grows_and_caps():
    """Пауза растёт 5, 15, 30, 60, 120 и дальше держится на 300 секундах."""
    assert [entry.bot_retry_delay(n) for n in range(4)] == [5, 15, 30, 60]
    assert entry.bot_retry_delay(5) == 300
    assert entry.bot_retry_delay(50) == 300


async def test_network_failure_restarts_bot(settings, session_factory, caplog):
    """Сбой сети: бот поднимается заново, пауза между попытками растёт."""
    calls, slept = [], []

    async def runner(*args, **kwargs):
        calls.append(1)
        return entry.BOT_STOPPED if len(calls) > 3 else entry.BOT_RETRY

    async def fake_sleep(delay):
        slept.append(delay)

    with caplog.at_level(logging.WARNING):
        ok = await entry.run_bot_forever(settings, session_factory, None,
                                         runner=runner, sleep=fake_sleep)
    assert ok is True and len(calls) == 4
    assert slept == [5, 15, 30]
    assert "Повторю запуск бота через 5 с" in caplog.text


async def test_bad_token_is_not_retried(settings, session_factory):
    """Неверный токен повторять нечего: супервизор выходит сразу, паузы не ждёт."""
    calls, slept = [], []

    async def runner(*args, **kwargs):
        calls.append(1)
        return entry.BOT_FATAL

    async def fake_sleep(delay):
        slept.append(delay)

    assert await entry.run_bot_forever(settings, session_factory, None,
                                       runner=runner, sleep=fake_sleep) is False
    assert len(calls) == 1 and slept == []


async def test_retry_counter_resets_after_long_run(settings, session_factory):
    """Бот работал долго, потом упал: это новый сбой, пауза снова начинается с 5 секунд."""
    calls, slept, now = [], [], [0.0]

    async def runner(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            now[0] += entry.BOT_RUN_OK_SEC + 1  # первый запуск был долгим
        return entry.BOT_STOPPED if len(calls) > 1 else entry.BOT_RETRY

    async def fake_sleep(delay):
        slept.append(delay)

    await entry.run_bot_forever(settings, session_factory, None, runner=runner,
                                sleep=fake_sleep, clock=lambda: now[0])
    assert slept == [5]


async def test_site_keeps_running_when_bot_fails(settings, monkeypatch, caplog):
    """main(): бот падает сразу, а сайт работает до своей остановки, процесс не завершается с ошибкой."""
    settings.BOT_TOKEN = "bad"
    settings.RUN_BOT = True
    settings.RUN_WEB = True
    web_finished = []

    async def fake_serve(s):
        await asyncio.sleep(0.3)  # за это время бот успевает упасть
        web_finished.append(True)

    monkeypatch.setattr(entry, "get_settings", lambda: settings)
    monkeypatch.setattr(entry, "serve_web", fake_serve)
    with caplog.at_level(logging.ERROR):
        await entry.main()  # без SystemExit
    assert web_finished == [True]
    assert "BOT_TOKEN записан неверно" in caplog.text
