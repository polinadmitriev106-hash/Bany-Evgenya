"""Общие зависимости веб-части: настройки, сессия БД, текущий пользователь, шаблоны."""

import secrets
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from app import db
from app.config import PACKAGES, Settings
from app.models import User
from app.services import auth
from app.services.ratelimit import RateLimiter
from app.timeutil import utcnow

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))  # автоэкранирование включено

# Подписи для интерфейса сайта (в боте свои тексты с эмодзи, см. app/bot/texts.py)
TEMPLATE_LABELS = {"banya_portfolio": "Портфолио бани", "before_after": "До / После", "simple": "Просто красиво"}
ASPECT_LABELS = {"9:16": "Вертикальный", "1:1": "Квадрат", "16:9": "Широкий"}
STATUS_LABELS = {"queued": "В очереди", "processing": "Монтируется", "done": "Готов",
                 "failed": "Не получилось", "expired": "Удалён"}
PROVIDER_LABELS = {"demo": "Обычный", "replicate": "ИИ-видео"}
MONTHS = ("янв.", "февр.", "марта", "апр.", "мая", "июня", "июля", "авг.", "сент.", "окт.", "нояб.", "дек.")
MSK = timedelta(hours=3)  # время в базе в UTC, на сайте показываем московское


def ru_datetime(value: datetime | None, with_time: bool = True) -> str:
    """«25 окт., 14:30» по Москве. Год добавляем, только если он не текущий."""
    if value is None:
        return ""
    local = value + MSK
    text = f"{local.day} {MONTHS[local.month - 1]}"
    if local.year != (utcnow() + MSK).year:
        text += f" {local.year}"
    return f"{text}, {local:%H:%M}" if with_time else text


templates.env.filters["ru_datetime"] = ru_datetime
templates.env.globals.update(template_labels=TEMPLATE_LABELS, aspect_labels=ASPECT_LABELS,
                             status_labels=STATUS_LABELS, provider_labels=PROVIDER_LABELS)


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


async def get_session() -> AsyncIterator[AsyncSession]:
    async with db.get_session_factory()() as session:
        yield session


async def current_user(request: Request, session: AsyncSession) -> User | None:
    settings = get_settings(request)
    user_id = auth.read_session(settings.SECRET_KEY, request.cookies.get(auth.SESSION_COOKIE))
    if user_id is None:
        return None
    user = await session.get(User, user_id)
    if user is None or user.is_banned or user.deleted_at is not None:
        return None
    return user


def is_admin(request: Request) -> bool:
    settings = get_settings(request)
    if not settings.ADMIN_TOKEN:
        return False
    return auth.read_admin_session(settings.SECRET_KEY, request.cookies.get(auth.ADMIN_COOKIE))


def client_key(request: Request) -> str:
    """Адрес посетителя для счётчиков частоты.

    За прокси (nginx) в request.client.host лежит адрес самого прокси, и тогда лимит
    считался бы общим сразу на всех посетителей. Поэтому при TRUST_PROXY=true берём
    первый адрес из X-Forwarded-For — доверять этому заголовку можно только за своим прокси.
    """
    if get_settings(request).TRUST_PROXY:
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


def rate_ok(request: Request, name: str) -> bool:
    """Пускаем ли этот запрос. Счётчики — в app.state, рядом с настройками приложения."""
    counter: RateLimiter = getattr(request.app.state, name)
    return counter.allow(client_key(request))


def site_updated(settings: Settings) -> str:
    """Дата в подвале: из SITE_UPDATED, иначе сегодняшняя. Правило проекта — обновлять при каждой публикации."""
    if settings.SITE_UPDATED.strip():
        return settings.SITE_UPDATED.strip()
    today = utcnow() + MSK
    return f"{today.day:02d}.{today.month:02d}.{today.year}"


def csp_nonce(request: Request) -> str:
    """Одноразовая метка для встроенных скриптов страницы.

    Метку выдают в app/web/main.py и ту же самую ставят в заголовок Content-Security-Policy,
    а шаблоны — в тег script. Браузер выполняет только те скрипты, у которых метка совпала:
    чужой скрипт, вставленный через дыру в шаблоне, останется лежать текстом.
    """
    nonce = getattr(request.state, "csp_nonce", "")
    if not nonce:
        # страницу отрисовали без middleware — так бывает в отдельных тестах
        nonce = secrets.token_urlsafe(16)
        request.state.csp_nonce = nonce
    return nonce


def render(request: Request, name: str, status_code: int = 200, **context):
    settings = get_settings(request)
    updated = site_updated(settings)
    base = {"bot_username": settings.BOT_USERNAME, "packages": PACKAGES, "settings": settings,
            "site_updated": updated, "site_updated_year": updated[-4:],
            "csp_nonce": csp_nonce(request)}
    return templates.TemplateResponse(request, name, {**base, **context}, status_code=status_code)


def cookie_kwargs(settings: Settings, max_age: int) -> dict:
    """Безопасные параметры cookie: HttpOnly, SameSite=Lax и Secure на https."""
    return {"max_age": max_age, "httponly": True, "samesite": "lax", "secure": settings.is_https}
