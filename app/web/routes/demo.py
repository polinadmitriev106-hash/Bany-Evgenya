"""Демо-страница /demo: ролик из фото без Telegram. Работает только при DEMO_MODE=true, иначе 404."""

import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from starlette.datastructures import UploadFile

from app.services import demo
from app.web.deps import ASPECT_LABELS, TEMPLATE_LABELS, get_settings, rate_ok, render

router = APIRouter(prefix="/demo")
JOB_ID = re.compile(r"^[0-9a-f]{32}$")


def _ensure_enabled(request: Request) -> None:
    if not get_settings(request).DEMO_MODE:
        raise HTTPException(status_code=404)


def _form(request: Request, error: str | None = None, status_code: int = 200):
    settings = get_settings(request)
    return render(request, "demo.html", error=error, status_code=status_code,
                  template_names=TEMPLATE_LABELS, aspect_names=ASPECT_LABELS,
                  max_photos=settings.DEMO_MAX_PHOTOS, max_mb=settings.MAX_PHOTO_MB,
                  ttl=settings.DEMO_TTL_MINUTES)


def _get_job(job_id: str) -> demo.DemoJob:
    job = demo.JOBS.get(job_id) if JOB_ID.match(job_id) else None
    if job is None:
        raise HTTPException(status_code=404)
    return job


@router.get("")
async def demo_page(request: Request):
    _ensure_enabled(request)
    return _form(request)


@router.post("")
async def demo_create(request: Request):
    _ensure_enabled(request)
    settings = get_settings(request)
    # Монтаж занимает процессор и диск: без счётчика один скрипт займёт очередь целиком
    if not rate_ok(request, "rate_demo"):
        return _form(request, "Слишком много запусков подряд. Подождите несколько минут.", 429)
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > demo.max_upload_bytes(settings):
        return _form(request, f"Слишком большие файлы: не больше {settings.MAX_PHOTO_MB} МБ на фото.", 413)
    form = await request.form(max_files=settings.DEMO_MAX_PHOTOS + 1)
    uploads = [f for f in form.getlist("photos") if isinstance(f, UploadFile) and f.filename]
    if len(uploads) > settings.DEMO_MAX_PHOTOS:
        return _form(request, f"Можно не больше {settings.DEMO_MAX_PHOTOS} фото.", 400)
    limit = settings.MAX_PHOTO_MB * 1024 * 1024
    files: list[bytes] = []
    for upload in uploads:
        data = await upload.read(limit + 1)  # читаем не больше лимита + 1 байт
        if len(data) > limit:
            return _form(request, f"Фото «{upload.filename}» больше {settings.MAX_PHOTO_MB} МБ.", 413)
        files.append(data)
    try:
        job = await demo.create_job(settings, files, str(form.get("template", "")), str(form.get("aspect", "")),
                                    str(form.get("caption", "")))
    except demo.DemoError as exc:
        return _form(request, str(exc), 400)
    return RedirectResponse(f"/demo/{job.id}", status_code=303)


@router.get("/{job_id}")
async def demo_job(request: Request, job_id: str):
    _ensure_enabled(request)
    return render(request, "demo_job.html", job=_get_job(job_id), template_names=TEMPLATE_LABELS)


@router.get("/{job_id}/status")
async def demo_status(request: Request, job_id: str):
    """Фрагмент со статусом: HTMX опрашивает его раз в 2 секунды, пока ролик не готов."""
    _ensure_enabled(request)
    return render(request, "_demo_status.html", job=_get_job(job_id))


@router.get("/{job_id}/video.mp4")
async def demo_video(request: Request, job_id: str):
    _ensure_enabled(request)
    job = _get_job(job_id)
    if job.status != "done" or not job.result_path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(job.result_path, media_type="video/mp4", filename="demo-rolik.mp4",
                        content_disposition_type="inline")
