"""Личный кабинет: вход по одноразовой ссылке из бота, история роликов, выход.

GET /login только показывает кнопку «Войти» и ничего не гасит: Telegram и почтовые сервисы
иногда сами открывают ссылки. Токен расходуется только POST-запросом.
"""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import auth, jobs
from app.web.deps import cookie_kwargs, current_user, get_session, get_settings, render

router = APIRouter()


@router.get("/login")
async def login_page(request: Request, token: str = "", session: AsyncSession = Depends(get_session)):
    valid = bool(token) and await auth.peek_login_token(session, token)
    return render(request, "login.html", token=token, valid=valid)


@router.post("/login")
async def login(request: Request, token: str = Form(""), session: AsyncSession = Depends(get_session)):
    settings = get_settings(request)
    user_id = await auth.consume_login_token(session, token) if token else None
    if user_id is None:
        return render(request, "login.html", token="", valid=False, status_code=403)
    resp = RedirectResponse("/cabinet", status_code=303)
    resp.set_cookie(auth.SESSION_COOKIE, auth.make_session(settings.SECRET_KEY, user_id),
                    **cookie_kwargs(settings, auth.SESSION_MAX_AGE))
    return resp


async def _cabinet_context(request: Request, session: AsyncSession):
    user = await current_user(request, session)
    if user is None:
        return None
    return {"user": user, "jobs": await jobs.user_jobs(session, user.id, 20)}


@router.get("/cabinet")
async def cabinet(request: Request, session: AsyncSession = Depends(get_session)):
    ctx = await _cabinet_context(request, session)
    if ctx is None:
        return RedirectResponse("/login", status_code=303)
    return render(request, "cabinet.html", **ctx)


@router.get("/cabinet/jobs")
async def cabinet_jobs(request: Request, session: AsyncSession = Depends(get_session)):
    """Фрагмент со списком роликов: HTMX обновляет его раз в 5 секунд."""
    ctx = await _cabinet_context(request, session)
    if ctx is None:
        return render(request, "_jobs.html", jobs=[], status_code=401)
    return render(request, "_jobs.html", **ctx)


@router.get("/logout")
async def logout():
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(auth.SESSION_COOKIE)
    return resp
