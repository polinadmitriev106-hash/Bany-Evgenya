"""Провайдер demo: ролик из фото без всяких ключей, только Pillow + локальный ffmpeg."""

import asyncio
from pathlib import Path

from app.config import Settings
from app.video import ffmpeg, imageprep
from app.video.base import RenderRequest

# Шаблоны: какие движения камеры и переходы использовать
TEMPLATES: dict[str, dict] = {
    "banya_portfolio": {
        "motions": ["zoom_in", "pan_right", "zoom_out", "pan_left"],
        "transitions": ["fade", "slideleft", "circleopen"],
    },
    "before_after": {
        "motions": ["zoom_in", "zoom_in"],
        "transitions": ["wipeleft"],
        "labels": ["ДО", "ПОСЛЕ"],
    },
    "simple": {
        "motions": ["zoom_in", "zoom_out", "pan_left", "pan_right"],
        "transitions": ["fade", "circleopen", "slideleft"],
    },
}


def video_params(settings: Settings, size: tuple[int, int]) -> ffmpeg.VideoParams:
    return ffmpeg.VideoParams(width=size[0], height=size[1], fps=settings.VIDEO_FPS,
                              photo_seconds=settings.PHOTO_SECONDS, transition_sec=settings.TRANSITION_SEC)


def build_overlays(req: RenderRequest, settings: Settings) -> list[ffmpeg.Overlay]:
    """PNG-слои поверх видео: подпись на первом кадре и водяной знак на всём ролике."""
    req.frames_dir.mkdir(parents=True, exist_ok=True)
    overlays: list[ffmpeg.Overlay] = []
    if req.caption:
        path = req.frames_dir / "caption.png"
        imageprep.caption_overlay(req.size, req.caption, settings.FONT_PATH).save(path)
        overlays.append(ffmpeg.Overlay(path, 0, settings.PHOTO_SECONDS))
    if req.watermark:
        path = req.frames_dir / "watermark.png"
        imageprep.watermark_overlay(req.size, req.watermark, settings.FONT_PATH).save(path)
        overlays.append(ffmpeg.Overlay(path))
    return overlays


class DemoProvider:
    name = "demo"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def render(self, req: RenderRequest) -> Path:
        s = self.settings
        tpl = TEMPLATES.get(req.template, TEMPLATES["simple"])
        # работа с картинками блокирует поток, поэтому выносим её в отдельный поток
        frames = await asyncio.to_thread(
            imageprep.prepare_frames, req.photos, req.size, req.frames_dir, s.FONT_PATH,
            tpl.get("labels"), req.end_card,
        )
        overlays = await asyncio.to_thread(build_overlays, req, s)
        motions = list(tpl["motions"])
        if req.end_card:
            # концовка: мягкий зум, чтобы текст не уезжал за край
            motions = [motions[i % len(motions)] for i in range(len(frames) - 1)] + ["zoom_in"]
        cmd = ffmpeg.build_slideshow_command(
            frames, motions, tpl["transitions"], video_params(s, req.size), req.result_path,
            overlays, ffmpeg_path=s.FFMPEG_PATH,
        )
        await ffmpeg.run_ffmpeg(cmd, timeout=s.RENDER_TIMEOUT_SEC)
        return req.result_path
