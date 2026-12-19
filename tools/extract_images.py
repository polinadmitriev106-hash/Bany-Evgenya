"""Достаёт base64-картинки из дизайн-файла в отдельные .jpg.

Дизайн сайта — один HTML, фото внутри base64. Первая картинка в разметке — герой,
дальше 18 работ в порядке галереи.

Запуск из корня проекта:
    python tools/extract_images.py "путь/к/первый-экран-выбранный.html"
"""

import base64
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "app" / "web" / "static" / "works"

PATTERN = re.compile(r'src="data:image/([a-z+]+);base64,([A-Za-z0-9+/=]+)"')


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("укажите файл дизайна: python tools/extract_images.py <дизайн.html>")
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUT
    out.mkdir(parents=True, exist_ok=True)

    html = src.read_text(encoding="utf-8")
    matches = list(PATTERN.finditer(html))

    for i, m in enumerate(matches):
        ext = "jpg" if m.group(1) in ("jpeg", "jpg") else m.group(1)
        name = "hero.jpg" if i == 0 else f"work-{i:02d}.{ext}"
        (out / name).write_bytes(base64.b64decode(m.group(2)))
        print(f"{name}: {len(m.group(2)) * 3 // 4} байт")

    print(f"всего картинок: {len(matches)} -> {out}")


if __name__ == "__main__":
    main()