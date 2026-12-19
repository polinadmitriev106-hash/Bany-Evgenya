"""Рисует 4 демо-картинки «интерьер бани» через Pillow (никаких чужих фото и лицензий).

Запуск: python scripts/make_example_photos.py  ->  examples/photos/01.jpg ... 04.jpg
"""

import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "examples" / "photos"
W, H = 1200, 1600  # вертикальные «фото», как с телефона


def wood_wall(draw: ImageDraw.ImageDraw, box, base, rnd: random.Random, vertical=False) -> None:
    """Вагонка: полосы досок с прожилками."""
    x0, y0, x1, y1 = box
    step = 70
    rng = range(x0, x1, step) if vertical else range(y0, y1, step)
    for pos in rng:
        shade = rnd.randint(-18, 18)
        color = tuple(max(0, min(255, c + shade)) for c in base)
        if vertical:
            draw.rectangle([pos, y0, pos + step - 3, y1], fill=color)
        else:
            draw.rectangle([x0, pos, x1, pos + step - 3], fill=color)
        for _ in range(6):  # прожилки
            dark = tuple(max(0, c - 30) for c in color)
            if vertical:
                x = pos + rnd.randint(5, step - 8)
                draw.line([x, y0, x + rnd.randint(-6, 6), y1], fill=dark, width=1)
            else:
                y = pos + rnd.randint(5, step - 8)
                draw.line([x0, y, x1, y + rnd.randint(-6, 6)], fill=dark, width=1)


def warm_light(img: Image.Image, center, radius) -> Image.Image:
    """Тёплое свечение подсветки."""
    glow = Image.new("RGB", img.size, (0, 0, 0))
    d = ImageDraw.Draw(glow)
    cx, cy = center
    d.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=(255, 190, 110))
    glow = glow.filter(ImageFilter.GaussianBlur(radius // 2))
    return Image.blend(img, Image.composite(glow, img, glow.convert("L")), 0.45)


def steam_room(rnd: random.Random) -> Image.Image:
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    wood_wall(d, (0, 0, W, H), (196, 150, 98), rnd)
    for i, y in enumerate((1000, 1200, 1400)):  # полки в 3 яруса
        depth = 120 + i * 40
        d.rectangle([60, y, W - 60, y + 40], fill=(222, 178, 120))
        d.rectangle([60, y + 40, W - 60, y + 40 + depth // 3], fill=(150, 104, 62))
    d.rectangle([0, 1520, W, H], fill=(110, 76, 46))
    return warm_light(img, (W // 2, 160), 260)


def rest_room(rnd: random.Random) -> Image.Image:
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    wood_wall(d, (0, 0, W, H), (180, 132, 84), rnd, vertical=True)
    d.rectangle([0, 1250, W, H], fill=(120, 82, 50))
    d.rectangle([250, 1000, 950, 1060], fill=(214, 168, 112))  # стол
    d.rectangle([290, 1060, 330, 1250], fill=(140, 96, 58))
    d.rectangle([870, 1060, 910, 1250], fill=(140, 96, 58))
    d.rectangle([380, 300, 820, 700], fill=(170, 210, 235), outline=(110, 76, 46), width=24)  # окно
    return warm_light(img, (600, 500), 300)


def entrance(rnd: random.Random) -> Image.Image:
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    wood_wall(d, (0, 0, W, H), (170, 120, 76), rnd)
    d.rectangle([380, 380, 820, 1450], fill=(120, 80, 46), outline=(80, 52, 30), width=20)  # дверь
    d.rectangle([450, 480, 750, 900], fill=(205, 160, 100))  # стекло в двери
    d.ellipse([740, 920, 780, 960], fill=(60, 40, 24))
    return warm_light(img, (600, 690), 220)


def corner(rnd: random.Random) -> Image.Image:
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    wood_wall(d, (0, 0, W // 2, H), (200, 156, 104), rnd, vertical=True)
    wood_wall(d, (W // 2, 0, W, H), (176, 130, 84), rnd)
    d.rectangle([700, 1050, 1100, 1450], fill=(70, 70, 74))  # печь
    for k in range(5):  # камни
        d.ellipse([730 + k * 70, 990, 800 + k * 70, 1060], fill=(110 + k * 8, 104, 98))
    return warm_light(img, (900, 950), 240)


def main() -> None:
    rnd = random.Random(42)  # одинаковый результат при каждом запуске
    OUT.mkdir(parents=True, exist_ok=True)
    for i, painter in enumerate((entrance, steam_room, corner, rest_room), start=1):
        path = OUT / f"{i:02d}.jpg"
        painter(rnd).save(path, "JPEG", quality=90)
        print("нарисовано:", path.relative_to(ROOT))


if __name__ == "__main__":
    sys.exit(main())
