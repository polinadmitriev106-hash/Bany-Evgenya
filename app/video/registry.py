"""Выбор видео-провайдера по VIDEO_PROVIDER. Без ключа всегда откатываемся на demo."""

import logging

from app.config import Settings
from app.video.base import VideoProvider
from app.video.demo import DemoProvider
from app.video.replicate import ReplicateProvider

log = logging.getLogger(__name__)


def is_ai(name: str) -> bool:
    return name != "demo"


def ai_available(settings: Settings) -> bool:
    return bool(settings.REPLICATE_API_TOKEN and settings.REPLICATE_MODEL)


def get_video_provider(settings: Settings, name: str | None = None) -> VideoProvider:
    name = (name or settings.VIDEO_PROVIDER).lower()
    if name == "replicate":
        if ai_available(settings):
            return ReplicateProvider(settings)
        log.warning("VIDEO_PROVIDER=replicate, но REPLICATE_API_TOKEN или REPLICATE_MODEL пусты: работаю на demo")
    elif name != "demo":
        log.warning("Неизвестный VIDEO_PROVIDER=%s: работаю на demo", name)
    return DemoProvider(settings)


def default_provider_name(settings: Settings) -> str:
    """Какой провайдер предлагать пользователю по умолчанию."""
    return "replicate" if settings.VIDEO_PROVIDER.lower() == "replicate" and ai_available(settings) else "demo"
