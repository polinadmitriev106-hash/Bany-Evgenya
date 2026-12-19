"""Демо без Telegram: фото с сайта -> тот же монтаж, что у бота (video-провайдер demo).

Работает только при DEMO_MODE=true. В базу ничего не пишем: состояние задач держим в памяти,
файлы лежат в MEDIA_DIR/demo/<id>/ и удаляются через DEMO_TTL_MINUTES.
"""

import asyncio
import logging
import shutil
import time
import uuid
import weakref
from dataclasses import dataclass, field
from pathlib import Path

from app.config import Settings
from app.services.worker import safe_error
from app.video import imageprep
from app.video.base import SIZES, RenderRequest
from app.video.demo import TEMPLATES
from app.video.registry import get_video_provider

log = logging.getLogger(__name__)
CAPTION_MAX = 40


class DemoError(ValueError):
    """Понятная пользователю ошибка во входных данных."""


@dataclass
class DemoJob:
    id: str
    folder: Path
    template: str
    aspect: str
    status: str = "queued"  # queued | processing | done | failed
    error: str | None = None
    created: float = field(default_factory=time.time)

    @property
    def result_path(self) -> Path:
        return self.folder / "result.mp4"


# id -> задача. Хранится в памяти процесса: после перезапуска демо-задачи просто пропадают
JOBS: dict[str, DemoJob] = {}
_tasks: set[asyncio.Task] = set()
# свой семафор на каждый цикл событий (в тестах их много)
_semaphores: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


def demo_dir(settings: Settings) -> Path:
    return Path(settings.MEDIA_DIR) / "demo"


def max_upload_bytes(settings: Settings) -> int:
    """Верхняя граница всего запроса: все фото плюс запас на поля формы."""
    return settings.DEMO_MAX_PHOTOS * settings.MAX_PHOTO_MB * 1024 * 1024 + 1024 * 1024


def validate_choice(template: str, aspect: str, count: int, settings: Settings) -> None:
    if template not in TEMPLATES:
        raise DemoError("Неизвестный шаблон.")
    if aspect not in SIZES:
        raise DemoError("Неизвестный формат.")
    if count < 1:
        raise DemoError("Выберите хотя бы одно фото.")
    if count > settings.DEMO_MAX_PHOTOS:
        raise DemoError(f"Можно не больше {settings.DEMO_MAX_PHOTOS} фото.")
    if template == "before_after" and count != 2:
        raise DemoError("Для шаблона «До / После» нужно ровно 2 фото: сначала ДО, потом ПОСЛЕ.")


def save_photos(files: list[bytes], folder: Path, settings: Settings) -> list[Path]:
    """Проверяет размер и что это картинка, сохраняет очищенные JPEG без EXIF."""
    limit = settings.MAX_PHOTO_MB * 1024 * 1024
    photos_dir = folder / "photos"
    photos_dir.mkdir(parents=True, exist_ok=True)
    result: list[Path] = []
    for i, data in enumerate(files, start=1):
        if len(data) > limit:
            raise DemoError(f"Фото {i} больше {settings.MAX_PHOTO_MB} МБ.")
        raw = photos_dir / f"raw_{i:02d}"
        clean = photos_dir / f"{i:02d}.jpg"
        raw.write_bytes(data)
        try:
            imageprep.sanitize_photo(raw, clean)
        except imageprep.BadImage as exc:
            raise DemoError(f"Файл {i} не похож на фото. Подойдут JPEG, PNG или WEBP.") from exc
        finally:
            raw.unlink(missing_ok=True)
        result.append(clean)
    return result


def cleanup(settings: Settings, now: float | None = None) -> int:
    """Удаляет демо-задачи и папки старше DEMO_TTL_MINUTES. Возвращает число удалённых."""
    now = now or time.time()
    border = now - settings.DEMO_TTL_MINUTES * 60
    removed = 0
    for job_id, job in list(JOBS.items()):
        if job.created < border and job.status in ("done", "failed"):
            JOBS.pop(job_id, None)
    root = demo_dir(settings)
    if root.is_dir():
        for folder in root.iterdir():
            job = JOBS.get(folder.name)
            if job is not None and job.status in ("queued", "processing"):
                continue
            if folder.stat().st_mtime < border:
                shutil.rmtree(folder, ignore_errors=True)
                JOBS.pop(folder.name, None)
                removed += 1
    return removed


async def create_job(settings: Settings, files: list[bytes], template: str, aspect: str,
                     caption: str = "") -> DemoJob:
    """Проверяет фото и ставит монтаж в фон. Ошибки во входных данных: DemoError."""
    validate_choice(template, aspect, len(files), settings)
    caption = " ".join(caption.split())[:CAPTION_MAX]
    cleanup(settings)
    job_id = uuid.uuid4().hex
    folder = demo_dir(settings) / job_id
    try:
        photos = await asyncio.to_thread(save_photos, files, folder, settings)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    job = DemoJob(id=job_id, folder=folder, template=template, aspect=aspect)
    JOBS[job_id] = job
    req = RenderRequest(photos=photos, template=template, aspect=aspect, out_dir=folder,
                        caption=caption or None, watermark=settings.WATERMARK_TEXT or None,
                        end_card=settings.END_CARD_TEXT or None)
    task = asyncio.create_task(_render(settings, job, req))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return job


async def _render(settings: Settings, job: DemoJob, req: RenderRequest) -> None:
    loop = asyncio.get_running_loop()
    if loop not in _semaphores:
        _semaphores[loop] = asyncio.Semaphore(max(1, settings.MAX_PARALLEL_JOBS))
    async with _semaphores[loop]:  # не больше MAX_PARALLEL_JOBS монтажей одновременно
        job.status = "processing"
        try:
            # тот же движок, что у бота; в демо всегда бесплатный провайдер demo
            await get_video_provider(settings, "demo").render(req)
            job.status = "done"
        except Exception as exc:
            job.status = "failed"
            job.error = "Не получилось собрать ролик. Попробуйте другие фото."
            log.warning("Демо-ролик %s не собрался: %s", job.id, safe_error(exc, settings))
        finally:
            shutil.rmtree(job.folder / "photos", ignore_errors=True)
            shutil.rmtree(job.folder / "frames", ignore_errors=True)


async def cleanup_loop(settings: Settings, every_sec: int = 300) -> None:
    while True:
        await asyncio.sleep(every_sec)
        try:
            cleanup(settings)
        except Exception:
            log.exception("Ошибка очистки демо-файлов")
