"""Общий интерфейс видео-провайдеров."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

# размер кадра под каждый формат
SIZES: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
}


@dataclass
class RenderRequest:
    photos: list[Path]  # уже очищенные от EXIF фото
    template: str  # banya_portfolio | before_after | simple
    aspect: str  # 9:16 | 1:1 | 16:9
    out_dir: Path  # папка задачи: туда кладём frames/ и result.mp4
    caption: str | None = None
    watermark: str | None = None  # None = без водяного знака
    end_card: str | None = None  # None = без концовки
    external_ids: list[str] = field(default_factory=list)  # провайдер может записать id задач

    @property
    def size(self) -> tuple[int, int]:
        return SIZES[self.aspect]

    @property
    def frames_dir(self) -> Path:
        return self.out_dir / "frames"

    @property
    def result_path(self) -> Path:
        return self.out_dir / "result.mp4"


class VideoProvider(Protocol):
    name: str

    async def render(self, req: RenderRequest) -> Path:
        """Собирает ролик и возвращает путь к mp4."""
        ...
