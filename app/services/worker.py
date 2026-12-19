"""Фоновый воркер: берёт задачи из очереди по одной, монтирует ролик и отправляет его в Telegram."""

import asyncio
import logging
import shutil

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import FSInputFile
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot import texts
from app.config import Settings
from app.models import Job, JobStatus
from app.services import jobs, webhook
from app.services.cleanup import job_dir
from app.video import imageprep
from app.video.base import SIZES, RenderRequest
from app.video.demo import video_params
from app.video.ffmpeg import slideshow_duration
from app.video.registry import get_video_provider

log = logging.getLogger(__name__)
VIDEO_LIMIT = 49 * 1024 * 1024  # до 49 МБ шлём как видео
DOCUMENT_LIMIT = 50 * 1024 * 1024  # до 50 МБ как документ, больше: только ссылка на кабинет


def safe_error(exc: Exception, settings: Settings) -> str:
    """Короткий текст ошибки без ключей и токенов."""
    text = f"{type(exc).__name__}: {exc}"[:500]
    for secret in settings.secrets_list():
        text = text.replace(secret, "***")
    return text


class JobWorker:
    def __init__(self, bot, settings: Settings, session_factory: async_sessionmaker[AsyncSession], providers=None):
        self.bot = bot
        self.settings = settings
        self.session_factory = session_factory
        self.queue: asyncio.Queue[int] = asyncio.Queue()
        self._providers = providers or {}  # имя -> провайдер (в тестах подставляем фейки)

    def provider(self, name: str):
        if name not in self._providers:
            self._providers[name] = get_video_provider(self.settings, name)
        return self._providers[name]

    def enqueue(self, job_id: int) -> None:
        self.queue.put_nowait(job_id)

    async def run(self) -> None:
        """Запускает MAX_PARALLEL_JOBS обработчиков, работают бесконечно."""
        await asyncio.gather(*(self._loop() for _ in range(max(1, self.settings.MAX_PARALLEL_JOBS))))

    async def _loop(self) -> None:
        while True:
            job_id = await self.queue.get()
            try:
                await self.process(job_id)
            except Exception:  # воркер не должен падать ни при каких ошибках
                log.exception("Неожиданная ошибка воркера на задаче %s", job_id)
            finally:
                self.queue.task_done()

    async def recover(self) -> None:
        """После рестарта: зависшие задачи вернуть деньгами, ждущие снова поставить в очередь."""
        async with self.session_factory() as session:
            failed, queued = await jobs.recover_jobs(session)
            for job in failed:
                await self._status(job, texts.JOB_FAILED)
        for job_id in queued:
            self.enqueue(job_id)

    async def _status(self, job: Job, text: str) -> None:
        """Обновляет одно статус-сообщение. «message is not modified» игнорируем."""
        if not job.status_chat_id or not job.status_message_id:
            return
        try:
            await self.bot.edit_message_text(text=text, chat_id=job.status_chat_id, message_id=job.status_message_id)
            return
        except TelegramBadRequest as exc:
            if "not modified" in str(exc):
                return
        except Exception as exc:
            log.warning("Не удалось обновить статус: %s", type(exc).__name__)
        try:  # старое сообщение не редактируется: шлём новое
            await self.bot.send_message(job.status_chat_id, text)
        except Exception as exc:
            log.warning("Не удалось отправить статус: %s", type(exc).__name__)

    async def _download_photos(self, session: AsyncSession, job: Job) -> list:
        photos_dir = job_dir(self.settings, job.uuid) / "photos"
        photos_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for photo in job.photos:
            raw = photos_dir / f"raw_{photo.position:02d}"
            clean = photos_dir / f"{photo.position:02d}.jpg"
            await self.bot.download(photo.tg_file_id, destination=raw)
            try:
                photo.width, photo.height = await asyncio.to_thread(imageprep.sanitize_photo, raw, clean)
            finally:
                raw.unlink(missing_ok=True)
            photo.path = str(clean)
            paths.append(clean)
        await session.commit()
        return paths

    async def _send_result(self, job: Job, path) -> str | None:
        size = path.stat().st_size
        chat_id = job.user.tg_id
        if size <= VIDEO_LIMIT:
            w, h = SIZES[job.aspect.value]
            msg = await self.bot.send_video(chat_id, FSInputFile(path, "rolik.mp4"), width=w, height=h,
                                            supports_streaming=True, caption=texts.VIDEO_READY)
            return msg.video.file_id if msg.video else None
        if size <= DOCUMENT_LIMIT:
            msg = await self.bot.send_document(chat_id, FSInputFile(path, "rolik.mp4"), caption=texts.VIDEO_READY)
            return msg.document.file_id if msg.document else None
        # ссылку на кабинет даём только если сайт действительно опубликован
        if self.settings.site_is_public:
            await self.bot.send_message(
                chat_id, texts.VIDEO_TOO_BIG.format(url=f"{self.settings.site_url}/cabinet"))
        else:
            await self.bot.send_message(chat_id, texts.VIDEO_TOO_BIG_NO_WEB)
        return None

    async def process(self, job_id: int) -> None:
        async with self.session_factory() as session:
            job = await jobs.get_job(session, job_id)
            if job is None or job.status != JobStatus.queued:
                return
            await jobs.mark_processing(session, job)
            await self._status(job, texts.JOB_PROCESSING)
            folder = job_dir(self.settings, job.uuid)
            try:
                photos = await self._download_photos(session, job)
                req = RenderRequest(
                    photos=photos, template=job.template.value, aspect=job.aspect.value, out_dir=folder,
                    caption=job.caption_title, watermark=self.settings.WATERMARK_TEXT if job.watermark else None,
                    end_card=self.settings.END_CARD_TEXT or None,
                )
                result = await self.provider(job.provider).render(req)
                self._remove_sources(job)
                job.external_ids = req.external_ids or None
                job.result_path = str(result)
                job.result_size_bytes = result.stat().st_size
                if job.provider == "demo":
                    n = len(photos) + (1 if req.end_card else 0)
                    job.duration_sec = slideshow_duration(n, video_params(self.settings, req.size))
                job.tg_file_id = await self._send_result(job, result)
                await jobs.mark_done(session, job)
            except Exception as exc:
                error = safe_error(exc, self.settings)
                await session.rollback()  # на случай, если упала сама база
                await session.refresh(job)
                self._remove_sources(job)
                log.warning("Задача %s упала: %s", job.id, error)
                await jobs.mark_failed(session, job, error)
                user_text = texts.BAD_IMAGE if isinstance(exc, imageprep.BadImage) else texts.JOB_FAILED
                await self._status(job, user_text)
                return
            await self._status(job, texts.JOB_DONE)
            await self._after_done(job)

    def _remove_sources(self, job: Job) -> None:
        """Исходные фото и временные кадры удаляем сразу после рендера."""
        folder = job_dir(self.settings, job.uuid)
        shutil.rmtree(folder / "photos", ignore_errors=True)
        shutil.rmtree(folder / "frames", ignore_errors=True)
        for photo in job.photos:
            photo.path = None

    async def _after_done(self, job: Job) -> None:
        if job.post_text:
            try:  # без parse_mode: разметка из ответа модели ничего не сломает
                await self.bot.send_message(job.user.tg_id, job.post_text, parse_mode=None)
            except Exception as exc:
                log.warning("Не удалось отправить пост: %s", type(exc).__name__)
        await webhook.send_event(self.settings, "job.done", {
            "job_id": job.uuid, "template": job.template.value, "aspect": job.aspect.value,
            "provider": job.provider, "credits": job.cost_credits,
        })
