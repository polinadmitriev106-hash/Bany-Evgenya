"""Собирает пример-ролик examples/example.mp4 провайдером demo (нужен ffmpeg).

Запуск: python scripts/make_example.py
"""

import asyncio
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.video import imageprep  # noqa: E402
from app.video.base import RenderRequest  # noqa: E402
from app.video.demo import DemoProvider  # noqa: E402

PHOTOS = ROOT / "examples" / "photos"
WORK = ROOT / "data" / "example_build"


async def main() -> None:
    if not sorted(PHOTOS.glob("*.jpg")):
        import make_example_photos

        make_example_photos.main()
    settings = Settings(_env_file=None, END_CARD_TEXT="Отделка бань под ключ · пишите в директ")
    clean = []
    for photo in sorted(PHOTOS.glob("*.jpg")):
        target = WORK / "photos" / photo.name
        imageprep.sanitize_photo(photo, target)  # как в боте: без EXIF
        clean.append(target)
    req = RenderRequest(photos=clean, template="banya_portfolio", aspect="9:16", out_dir=WORK,
                        caption="Парилка из липы под ключ", watermark=settings.WATERMARK_TEXT,
                        end_card=settings.END_CARD_TEXT)
    result = await DemoProvider(settings).render(req)
    target = ROOT / "examples" / "example.mp4"
    shutil.copy(result, target)
    shutil.rmtree(WORK, ignore_errors=True)
    print("готово:", target.relative_to(ROOT))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    asyncio.run(main())
