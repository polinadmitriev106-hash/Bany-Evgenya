"""Подготовка картинок через Pillow: очистка EXIF, подгонка под формат, подписи и метки."""

import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, UnidentifiedImageError

# защита от «бомб»: картинки больше 50 мегапикселей не открываем
Image.MAX_IMAGE_PIXELS = 50_000_000
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
TRANSPARENT = (0, 0, 0, 0)


class BadImage(ValueError):
    """Файл не картинка, формат не поддерживается или картинка слишком большая."""


def sanitize_photo(src: Path, dst: Path) -> tuple[int, int]:
    """Проверяет фото, поворачивает по EXIF и сохраняет JPEG БЕЗ метаданных (в т.ч. GPS)."""
    try:
        with Image.open(src) as probe:
            fmt = probe.format
            probe.verify()  # ловит битые файлы
        if fmt not in ALLOWED_FORMATS:
            raise BadImage(f"формат {fmt} не поддерживается")
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            clean = img.convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise BadImage("не удалось открыть картинку") from exc
    dst.parent.mkdir(parents=True, exist_ok=True)
    # новый файл без exif=...: Pillow не переносит метаданные сам
    clean.save(dst, "JPEG", quality=92)
    return clean.size


def load_font(font_path: Path, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(str(font_path), size)
    except OSError:
        return ImageFont.load_default(size)


def fit_to_canvas(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Подгоняет фото под размер кадра.

    Та же ориентация: обрезка по центру. Другая ориентация: фото целиком поверх размытой подложки.
    """
    w, h = size
    img = img.convert("RGB")
    same_orientation = (img.width >= img.height) == (w >= h) or abs(img.width / img.height - w / h) < 0.35
    if same_orientation:
        return ImageOps.fit(img, size, Image.Resampling.LANCZOS)
    background = ImageOps.fit(img, size, Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(40))
    background = Image.blend(background, Image.new("RGB", size, (0, 0, 0)), 0.35)
    fg = ImageOps.contain(img, size, Image.Resampling.LANCZOS)
    background.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return background


def _wrap(text: str, width_chars: int) -> str:
    return "\n".join(textwrap.wrap(text, width=width_chars)) or text


def caption_overlay(size: tuple[int, int], text: str, font_path: Path) -> Image.Image:
    """Прозрачный слой с подписью на полупрозрачной плашке (кладётся поверх первого кадра)."""
    w, h = size
    layer = Image.new("RGBA", size, TRANSPARENT)
    draw = ImageDraw.Draw(layer)
    font = load_font(font_path, int(min(w, h) * 0.065))
    wrapped = _wrap(text, 18 if w < h else 28)
    box = draw.multiline_textbbox((0, 0), wrapped, font=font, align="center", spacing=10)
    tw, th = box[2] - box[0], box[3] - box[1]
    pad = int(min(w, h) * 0.035)
    x, y = (w - tw) // 2, int(h * 0.70) - th // 2  # чуть выше низа: там интерфейс соцсетей
    draw.rounded_rectangle((x - pad, y - pad, x + tw + pad, y + th + pad), radius=pad, fill=(0, 0, 0, 150))
    draw.multiline_text((x - box[0], y - box[1]), wrapped, font=font, fill="white", align="center", spacing=10)
    return layer


def watermark_overlay(size: tuple[int, int], text: str, font_path: Path) -> Image.Image:
    """Прозрачный слой с небольшим водяным знаком в правом нижнем углу."""
    w, h = size
    layer = Image.new("RGBA", size, TRANSPARENT)
    draw = ImageDraw.Draw(layer)
    font = load_font(font_path, int(min(w, h) * 0.036))
    box = draw.textbbox((0, 0), text, font=font)
    margin = int(min(w, h) * 0.04)
    x, y = w - (box[2] - box[0]) - margin, h - (box[3] - box[1]) - margin * 2
    draw.text((x + 2, y + 2), text, font=font, fill=(0, 0, 0, 150))
    draw.text((x, y), text, font=font, fill=(255, 255, 255, 210))
    return layer


def draw_label(img: Image.Image, label: str, font_path: Path) -> Image.Image:
    """Крупная метка «ДО» / «ПОСЛЕ» в левом верхнем углу (с запасом от края под зум)."""
    img = img.convert("RGBA")
    w, h = img.size
    layer = Image.new("RGBA", img.size, TRANSPARENT)
    draw = ImageDraw.Draw(layer)
    font = load_font(font_path, int(min(w, h) * 0.11))
    x, y = int(w * 0.12), int(h * 0.12)
    box = draw.textbbox((x, y), label, font=font)
    pad = int(min(w, h) * 0.025)
    draw.rounded_rectangle((box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad), radius=pad,
                           fill=(0, 0, 0, 160))
    draw.text((x, y), label, font=font, fill=(255, 214, 120, 255))
    return Image.alpha_composite(img, layer).convert("RGB")


def end_card(size: tuple[int, int], text: str, font_path: Path) -> Image.Image:
    """Кадр-концовка: тёплый фон и текст по центру."""
    w, h = size
    img = Image.new("RGB", size, (58, 36, 22))
    draw = ImageDraw.Draw(img)
    for i in range(h):  # мягкий вертикальный градиент
        k = i / h
        draw.line([(0, i), (w, i)], fill=(int(58 + 60 * k), int(36 + 30 * k), int(22 + 10 * k)))
    font = load_font(font_path, int(min(w, h) * 0.07))
    wrapped = _wrap(text, 16 if w < h else 26)
    box = draw.multiline_textbbox((0, 0), wrapped, font=font, align="center", spacing=14)
    x, y = (w - (box[2] - box[0])) // 2 - box[0], (h - (box[3] - box[1])) // 2 - box[1]
    draw.multiline_text((x, y), wrapped, font=font, fill=(255, 236, 200), align="center", spacing=14)
    return img


def prepare_frames(photos: list[Path], size: tuple[int, int], frames_dir: Path, font_path: Path,
                   labels: list[str] | None = None, end_text: str | None = None) -> list[Path]:
    """Готовит PNG-кадры для ffmpeg: по одному на фото, плюс концовка (если задана)."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    result: list[Path] = []
    for i, photo in enumerate(photos):
        with Image.open(photo) as img:
            frame = fit_to_canvas(img, size)
        if labels and i < len(labels):
            frame = draw_label(frame, labels[i], font_path)
        path = frames_dir / f"{i:02d}.png"
        frame.save(path)
        result.append(path)
    if end_text:
        path = frames_dir / "end.png"
        end_card(size, end_text, font_path).save(path)
        result.append(path)
    return result


def compress_jpeg(path: Path, max_bytes: int = 1_000_000) -> bytes:
    """Сжимает картинку в JPEG не больше max_bytes (для отправки в ИИ-провайдер)."""
    with Image.open(path) as img:
        img = img.convert("RGB")
    quality = 90
    while True:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        if buf.tell() <= max_bytes:
            return buf.getvalue()
        if quality > 45:
            quality -= 15  # сначала понижаем качество
        else:
            img = img.resize((img.width * 3 // 4, img.height * 3 // 4))  # потом размер
            quality = 85
