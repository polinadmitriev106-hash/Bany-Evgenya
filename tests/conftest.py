"""Общие фикстуры: настройки без .env, SQLite в памяти, фейковые бот и Telegram."""

import io
import itertools
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, AnswerPreCheckoutQuery, TelegramMethod
from aiogram.types import Chat, Message
from aiogram.types import User as TgUser
from PIL import Image

from app import db
from app.config import Settings
from app.models import User
from app.services import users

BOT_TOKEN = "42:TEST-TOKEN-abcdef"


def pytest_collection_modifyitems(config, items):
    """Тесты с маркером ffmpeg пропускаем, если ffmpeg не установлен."""
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    skip = pytest.mark.skip(reason="ffmpeg не установлен")
    for item in items:
        if "ffmpeg" in item.keywords:
            item.add_marker(skip)


def make_jpeg(size=(800, 600), color=(180, 120, 70), exif: bytes | None = None) -> bytes:
    buf = io.BytesIO()
    kwargs = {"exif": exif} if exif else {}
    Image.new("RGB", size, color).save(buf, "JPEG", **kwargs)
    return buf.getvalue()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None, BOT_TOKEN=BOT_TOKEN, BOT_USERNAME="test_video_bot", SECRET_KEY="test-secret-key-123",
        DATABASE_URL="sqlite+aiosqlite:///:memory:", MEDIA_DIR=tmp_path / "media", ADMIN_TOKEN="",
        LLM_PROVIDER="mock", VIDEO_PROVIDER="demo", WEBHOOK_URL="", BASE_URL="http://testserver",
        ADMIN_TG_IDS="1000", PAYMENT_MODE="provider", PAYMENT_PROVIDER_TOKEN="TEST:provider",
        BOT_AUTO_ROUTE=False,  # в тестах не ходим в сеть за проверкой маршрута
    )


@pytest.fixture
async def session_factory(settings):
    factory = db.setup(settings.DATABASE_URL)
    await db.init_db()
    yield factory
    await db.dispose()


@pytest.fixture
async def session(session_factory):
    async with session_factory() as s:
        yield s


@pytest.fixture
async def user(session, settings) -> User:
    u, _ = await users.get_or_create(session, 555, "tester", "Тест", settings)
    return u


class FakeBot:
    """Записывает вызовы, как будто это aiogram.Bot. Для тестов воркера."""

    def __init__(self, photo_bytes: bytes | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.photo_bytes = photo_bytes or make_jpeg()
        self._ids = itertools.count(100)

    def named(self, name: str) -> list[dict]:
        return [kw for n, kw in self.calls if n == name]

    async def download(self, file_id, destination):
        self.calls.append(("download", {"file_id": file_id}))
        Path(destination).write_bytes(self.photo_bytes)

    async def send_video(self, chat_id, video, **kw):
        self.calls.append(("send_video", {"chat_id": chat_id, **kw}))
        return SimpleNamespace(video=SimpleNamespace(file_id=f"video-{next(self._ids)}"))

    async def send_document(self, chat_id, document, **kw):
        self.calls.append(("send_document", {"chat_id": chat_id, **kw}))
        return SimpleNamespace(document=SimpleNamespace(file_id=f"doc-{next(self._ids)}"))

    async def send_message(self, chat_id, text, **kw):
        self.calls.append(("send_message", {"chat_id": chat_id, "text": text, **kw}))
        return SimpleNamespace(message_id=next(self._ids), chat=SimpleNamespace(id=chat_id))

    async def edit_message_text(self, text, chat_id=None, message_id=None, **kw):
        self.calls.append(("edit_message_text", {"text": text, "chat_id": chat_id, "message_id": message_id}))
        return True


class RecordingSession(BaseSession):
    """Сессия aiogram без сети: запоминает все методы Bot API и возвращает правдоподобные ответы."""

    def __init__(self):
        super().__init__()
        self.requests: list[TelegramMethod] = []
        self._ids = itertools.count(1000)

    async def make_request(self, bot, method, timeout=None):
        self.requests.append(method)
        if isinstance(method, (AnswerCallbackQuery, AnswerPreCheckoutQuery)) or not hasattr(method, "chat_id"):
            return True
        chat_id = int(method.chat_id) if method.chat_id is not None else 1
        msg = Message(message_id=next(self._ids), date=datetime.now(), chat=Chat(id=chat_id, type="private"),
                      text=getattr(method, "text", None))
        return msg.as_(bot)

    async def stream_content(self, *args, **kwargs):  # pragma: no cover
        yield b""

    async def close(self):
        pass

    def texts(self) -> list[str]:
        return [m.text for m in self.requests if getattr(m, "text", None)]

    def of(self, cls) -> list:
        return [m for m in self.requests if isinstance(m, cls)]


@pytest.fixture
def tg_bot():
    return Bot(BOT_TOKEN, session=RecordingSession())


def tg_user(uid: int = 555) -> TgUser:
    return TgUser(id=uid, is_bot=False, first_name="Тест", username="tester")


class FakeWorker:
    def __init__(self):
        self.queued = []

    def enqueue(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def env(settings, session_factory, tg_bot):
    from app.bot import build_dispatcher
    from app.bot.handlers import make_video
    from app.llm.mock import MockLLM

    worker = FakeWorker()
    dp = build_dispatcher(settings, session_factory, MockLLM(), worker)
    make_video.album_middleware.latency = 0.05  # альбом собираем быстро

    async def feed(update):
        await dp.feed_update(tg_bot, update)

    return dp, feed, tg_bot.session, worker
