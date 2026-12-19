"""Ищет классы из шаблонов, для которых нет стилей.

Ловит самый частый след переписывания CSS: блок остался без оформления, потому что
класс выпал из стилей. Так было с `.note-card` и `.lead-status` после перехода
на тёмную тему.

Запуск из корня проекта:
    python tools/check_css_classes.py
    python tools/check_css_classes.py --verbose

Код возврата 1 — есть неописанные классы (удобно для проверки перед сдачей).
Классы, которые стилизуются из шаблона (в том числе через inline `style`),
перечислены в ALLOWED — у них оформление не в CSS.
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app" / "web" / "templates"
STYLES = [ROOT / "app" / "web" / "static" / "style.css", ROOT / "app" / "web" / "static" / "banya.css"]

# оформляются не в CSS: неиспользуемые макросы, хуки для JS, служебные обёртки
ALLOWED = {
    "logo-mark",     # макрос _icons.html, на сайте не используется
    "demo-video",    # хук для страницы демо, вид задаёт класс .frame
    "header-cta",    # вид задают .btn .fill .btn-sm
    "footer-nav",    # вид задаёт .site-nav
    "reviews",       # сетка задана inline в index.html
    "team",
}


def classes_in_templates() -> dict[str, set[str]]:
    """{класс: в каких шаблонах встречается}."""
    found: dict[str, set[str]] = {}
    for path in sorted(TEMPLATES.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r'class="([^"{}]*)"', text):
            for cls in match.group(1).split():
                cls = cls.strip()
                if cls and not cls.startswith(("{%", "{{")):
                    found.setdefault(cls, set()).add(path.name)
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description="Проверка покрытия классов CSS")
    ap.add_argument("--verbose", action="store_true", help="показать все классы")
    args = ap.parse_args()

    css = "\n".join(path.read_text(encoding="utf-8") for path in STYLES if path.is_file())
    used = classes_in_templates()

    missing = []
    for cls in sorted(used):
        if cls in ALLOWED:
            continue
        if not re.search(r"\." + re.escape(cls) + r"(?![\w-])", css):
            missing.append(cls)

    if args.verbose:
        for cls in sorted(used):
            mark = "нет" if cls in missing else "ок "
            print(f"  {mark}  .{cls:<28} {', '.join(sorted(used[cls]))}")
    else:
        print(f"классов в шаблонах: {len(used)}")

    if missing:
        print(f"\nНЕ ОПИСАНЫ в CSS ({len(missing)}):")
        for cls in missing:
            print(f"  .{cls}  — шаблоны: {', '.join(sorted(used[cls]))}")
        print("\nЛибо добавить стили, либо вписать класс в ALLOWED с пояснением.")
        return 1

    print("все классы описаны")
    return 0


if __name__ == "__main__":
    sys.exit(main())