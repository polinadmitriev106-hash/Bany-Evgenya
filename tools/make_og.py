"""Превью для соцсетей 1200×630 из реального фото работы.

Кладёт затемнение снизу и текст: строка о услуге, название, телефон.
Ничего выдуманного — только фото объекта и контакт с сайта.

Запуск из корня проекта (нужен Pillow, он в requirements):
    python tools/make_og.py
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC = ROOT / "app" / "web" / "static" / "works" / "hero.jpg"
DEFAULT_OUT = ROOT / "app" / "web" / "static" / "og.jpg"

W, H = 1200, 630
TITLE = "Отделка бань под ключ"
SUB = "Евгений. Отделка парных"
PHONE = "+7 (912) 633-63-19"

# шрифты с кириллицей из системы
FONT_DIR = Path("C:/Windows/Fonts")
FALLBACKS = [
    (FONT_DIR / "arialbd.ttf", FONT_DIR / "arial.ttf"),
    (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
     Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")),
]


def font_pair() -> tuple[Path, Path]:
    for bold, regular in FALLBACKS:
        if bold.is_file() and regular.is_file():
            return bold, regular
    sys.exit("не нашёл шрифты с кириллицей: положите DejaVu в tool или поправьте FALLBACKS")


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SRC
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUT
    bold_path, regular_path = font_pair()

    img = Image.open(src).convert("RGB")

    # кроп по центру под пропорции превью
    scale = max(W / img.width, H / img.height)
    resized = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left = (resized.width - W) // 2
    top = (resized.height - H) // 2
    card = resized.crop((left, top, left + W, top + H))

    # затемнение снизу под текст
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for y in range(H - 330, H):
        alpha = int(232 * ((y - (H - 330)) / 330) ** 0.7)
        draw.line([(0, y), (W, y)], fill=(18, 28, 22, alpha))
    card = Image.alpha_composite(card.convert("RGBA"), overlay)

    title_font = ImageFont.truetype(str(bold_path), 46)
    sub_font = ImageFont.truetype(str(regular_path), 27)
    phone_font = ImageFont.truetype(str(bold_path), 34)

    draw = ImageDraw.Draw(card)
    x = 64
    draw.text((x, H - 208), SUB, font=sub_font, fill=(226, 214, 190))
    draw.text((x, H - 158), TITLE, font=title_font, fill=(255, 252, 245))
    draw.text((x, H - 92), PHONE, font=phone_font, fill=(232, 196, 140))
    draw.rectangle([x, H - 226, x + 72, H - 222], fill=(181, 138, 84))

    out.parent.mkdir(parents=True, exist_ok=True)
    card.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
    print(f"записано: {out} ({out.stat().st_size} байт)")


if __name__ == "__main__":
    main()