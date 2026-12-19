"""Собирает автономную HTML-страницу из одной секции живого сайта — для скриншота.

Нужно потому, что headless Chrome на Windows не делает длинный снимок всей страницы
и не прокручивает к якорю перед снимком. Секция вынимается из живого HTML,
стили и картинки подключаются по абсолютным адресам через <base>.

Запуск из корня проекта при работающем сайте:
    python tools/stand_section.py services advantages work faq
    python tools/stand_section.py --out screenshots services
"""

import argparse
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TEMPLATE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<base href="{base}/">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Golos+Text:wght@400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{base}/static/style.css">
<link rel="stylesheet" href="{base}/static/banya.css">
<style>body{{margin:0}}.site-header{{display:none}}</style>
</head><body>
{body}
</body></html>"""


def main() -> None:
    ap = argparse.ArgumentParser(description="Стенд из секции живого сайта")
    ap.add_argument("sections", nargs="+", help="id секций, например services faq")
    ap.add_argument("--base", default="http://localhost:8000", help="адрес запущенного сайта")
    ap.add_argument("--out", default=str(ROOT / "docs" / "screenshots"), help="куда сохранять")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    html = urllib.request.urlopen(f"{args.base}/").read().decode("utf-8")

    for sid in args.sections:
        match = re.search(rf'(<section[^>]*id="{sid}".*?</section>)', html, re.S)
        if not match:
            print(f"секция «{sid}» не найдена")
            continue
        path = out_dir / f"stand-{sid}.html"
        path.write_text(TEMPLATE.format(base=args.base, body=match.group(1)), encoding="utf-8")
        print(f"собран: {path} ({len(match.group(1))} символов)")


if __name__ == "__main__":
    main()