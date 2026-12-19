"""Веб-часть на FastAPI: лендинг, кабинет, админка, отдача роликов владельцу."""

import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler as default_http_handler
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import ROOT_DIR, Settings
from app.models import Job
from app.services.ratelimit import RateLimiter
from app.web.deps import current_user, get_session, is_admin, render
from app.web.routes import admin, cabinet, demo, public

STATIC_DIR = Path(__file__).parent / "static"
EXAMPLES_DIR = ROOT_DIR / "examples"


def csp_value(settings: Settings, nonce: str) -> str:
    """Политика безопасности содержимого: что странице разрешено подгружать и выполнять.

    script-src перечисляет свои скрипты и те, у которых стоит наша метка. Вставленный через
    дыру в шаблоне чужой скрипт метки не имеет и не выполнится — это главная защита от XSS.

    style-src вынужденно разрешает встроенные стили: в шаблонах их много (style="..."),
    а на атрибут style метку повесить нельзя. Стили опасны куда меньше скриптов, и это
    осознанный размен, а не недосмотр.

    Шрифты и Google Analytics перечислены отдельно: без них страница потеряла бы шрифт
    Golos Text, а счётчик посещений молчал бы.
    """
    scripts = ["'self'", f"'nonce-{nonce}'"]
    images = ["'self'", "data:"]
    connect = ["'self'"]
    if settings.GA_MEASUREMENT_ID:
        scripts.append("https://www.googletagmanager.com")
        images += ["https://www.google-analytics.com", "https://www.googletagmanager.com"]
        connect += ["https://www.google-analytics.com", "https://www.googletagmanager.com"]
    return "; ".join([
        "default-src 'self'",
        "script-src " + " ".join(scripts),
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "img-src " + " ".join(images),
        "font-src 'self' https://fonts.gstatic.com",
        "connect-src " + " ".join(connect),
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="ФотоРолик", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    # счётчики частоты: свои у формы заявок и у демо, живут вместе с приложением
    app.state.rate_order = RateLimiter(settings.ORDER_LIMIT, settings.ORDER_WINDOW_MIN * 60)
    app.state.rate_demo = RateLimiter(settings.DEMO_LIMIT, settings.DEMO_WINDOW_MIN * 60)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    EXAMPLES_DIR.mkdir(exist_ok=True)
    app.mount("/examples", StaticFiles(directory=EXAMPLES_DIR), name="examples")
    app.include_router(public.router)
    app.include_router(cabinet.router)
    app.include_router(admin.router)
    app.include_router(demo.router)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        """Защитные заголовки ко всем ответам.

        X-Frame-Options: без него сайт можно встроить в чужую страницу и подменить кнопки.
        X-Content-Type-Options: браузер не должен угадывать тип файла по содержимому.
        Referrer-Policy: адрес страницы уходит на чужие сайты только как origin — иначе
        в Referer уезжал бы одноразовый токен входа в кабинет из адреса страницы.
        HSTS — только когда сайт уже на https: по http браузер его игнорирует, а на сервере
        за прокси без https он запер бы вход на http-адрес.

        Content-Security-Policy выдаётся на каждый запрос со свежей меткой: шаблоны ставят ту же
        метку на свои встроенные скрипты, поэтому чужой скрипт выполнить не получится.
        """
        request.state.csp_nonce = secrets.token_urlsafe(16)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Content-Security-Policy", csp_value(settings, request.state.csp_nonce))
        if settings.is_https:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.exception_handler(StarletteHTTPException)
    async def not_found_page(request: Request, exc: StarletteHTTPException):
        """Своя страница 404 для браузера. Для файлов и API отвечаем как раньше (JSON)."""
        if exc.status_code == 404 and "text/html" in request.headers.get("accept", ""):
            return render(request, "not_found.html", status_code=404)
        return await default_http_handler(request, exc)

    @app.get("/media/{job_uuid}.mp4")
    async def media(job_uuid: str, request: Request, session: AsyncSession = Depends(get_session)):
        """Ролик отдаём только владельцу (по сессии) или админу. Чужим: 404."""
        job = await session.scalar(select(Job).where(Job.uuid == job_uuid))
        user = await current_user(request, session)
        allowed = job is not None and (is_admin(request) or (user is not None and job.user_id == user.id))
        if not allowed or not job.result_path or not Path(job.result_path).is_file():
            raise HTTPException(status_code=404)
        return FileResponse(job.result_path, media_type="video/mp4", filename=f"rolik-{job.id}.mp4",
                            content_disposition_type="inline")

    return app
