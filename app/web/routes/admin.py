"""Простая админка /admin. Пустой ADMIN_TOKEN: админка выключена (404)."""

import secrets
import time

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job, Lead, LeadStatus
from app.services import auth, stats, totp, users
from app.web.deps import cookie_kwargs, get_session, get_settings, is_admin, render

router = APIRouter(prefix="/admin")
MAX_FAILS = 5
BLOCK_SECONDS = 600
# неудачные попытки входа: ip -> (счётчик, время первой ошибки). Хранится в памяти процесса.
attempts: dict[str, tuple[int, float]] = {}


def _login(request: Request, error: str | None = None, status_code: int = 200):
    """Страница входа. Когда включён второй фактор, в форме появляется поле для кода."""
    return render(request, "admin_login.html", error=error, status_code=status_code,
                  totp_required=bool(get_settings(request).ADMIN_TOTP_SECRET))


def _ensure_enabled(request: Request) -> None:
    if not get_settings(request).ADMIN_TOKEN:
        raise HTTPException(status_code=404)


def _blocked(ip: str) -> bool:
    count, first = attempts.get(ip, (0, 0.0))
    if count and time.monotonic() - first > BLOCK_SECONDS:
        attempts.pop(ip, None)
        return False
    return count >= MAX_FAILS


@router.get("")
async def admin_page(request: Request, q: str = "", session: AsyncSession = Depends(get_session)):
    _ensure_enabled(request)
    if not is_admin(request):
        return _login(request)
    found = await users.get_by_tg(session, int(q)) if q.strip().isdigit() else None
    last_jobs = list(await session.scalars(select(Job).order_by(Job.id.desc()).limit(50)))
    last_leads = list(await session.scalars(select(Lead).order_by(Lead.id.desc()).limit(50)))
    new_leads = await session.scalar(select(func.count()).select_from(Lead).where(Lead.status == LeadStatus.new))
    return render(request, "admin.html", stats=await stats.collect(session), jobs=last_jobs, leads=last_leads,
                  new_leads=new_leads or 0, q=q, found=found)


@router.post("/leads/{lead_id}/status")
async def lead_status(request: Request, lead_id: int, status: str = Form(...),
                      session: AsyncSession = Depends(get_session)):
    """Отметить заявку: новая, дозвонились, сделано, спам."""
    _ensure_enabled(request)
    if not is_admin(request):
        raise HTTPException(status_code=403)
    try:
        new_status = LeadStatus(status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Неизвестный статус") from exc
    lead = await session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404)
    lead.status = new_status
    await session.commit()
    return RedirectResponse("/admin#leads", status_code=303)


@router.post("/login")
async def admin_login(request: Request, token: str = Form(""), code: str = Form("")):
    _ensure_enabled(request)
    settings = get_settings(request)
    ip = request.client.host if request.client else "unknown"
    if _blocked(ip):
        return _login(request, "Слишком много попыток. Подождите 10 минут.", 429)
    # Токен и код проверяем вместе и отвечаем одинаково: иначе по тексту ошибки видно,
    # что токен угадан, и остаётся подобрать только код
    token_ok = secrets.compare_digest(token.encode(), settings.ADMIN_TOKEN.encode())
    code_ok = not settings.ADMIN_TOTP_SECRET or totp.verify(settings.ADMIN_TOTP_SECRET, code)
    if not (token_ok and code_ok):
        count, first = attempts.get(ip, (0, time.monotonic()))
        attempts[ip] = (count + 1, first)
        return _login(request, "Неверный токен или код.", 401)
    attempts.pop(ip, None)
    resp = RedirectResponse("/admin", status_code=303)
    resp.set_cookie(auth.ADMIN_COOKIE, auth.make_admin_session(settings.SECRET_KEY),
                    **cookie_kwargs(settings, auth.ADMIN_MAX_AGE))
    return resp


@router.get("/logout")
async def admin_logout():
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(auth.ADMIN_COOKIE)
    return resp
