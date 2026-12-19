"""Проверка собранного .docx без рендеринга: состав архива, таблицы, нужные фразы.

Нужна потому, что на машине может не быть LibreOffice, а глазами Word-файл не посмотреть.
Проверяет, что в печатную версию договора не попали рабочие пометки и личные данные.

Запуск из корня проекта:
    python tools/check_docx.py
    python tools/check_docx.py docs/договор.docx
"""

import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "docs" / "Договор на внутреннюю отделку бани (редакция 2).docx"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# что должно быть в договоре
MUST = [
    "ДОГОВОР ПОДРЯДА",
    "Бытовой подряд",
    "определяются индивидуально",
    "3% цены соответствующего этапа",
    "ст. 32 Закона о защите прав потребителей",
    "152-ФЗ",
    "Приложение 1. Смета",
    "Приложение 5. Акт приёмки этапа работ",
]

# что попасть не должно: рабочие пометки из .md
NO_WORK_NOTES = ["Что изменено относительно", "Что проверить у юриста", "На каких нормах построен"]

# личные данные из первой редакции договора
NO_PERSONAL = ["668606051500", "Юбилейная", "Банковские реквизиты"]


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not path.is_file():
        sys.exit(f"файл не найден: {path}")

    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        folders = [n for n in names if n.endswith("/")]
        print(f"файл: {path.name}")
        print(f"частей в архиве: {len(names)}, папок-записей: {len(folders)} (норма — 0)")
        required = all(p in names for p in ("[Content_Types].xml", "word/document.xml"))
        print("обязательные части на месте:", required)
        root = ET.fromstring(z.read("word/document.xml"))

    body = root.find(f"{W}body")
    text = "".join(t.text or "" for t in root.iter(f"{W}t"))
    print(f"абзацев: {len(list(body.iter(f'{W}p')))} | таблиц: {len(list(body.iter(f'{W}tbl')))}")
    print(f"символов текста: {len(text)}")

    print("\n--- должно быть ---")
    for item in MUST:
        print(("OK   " if item.lower() in text.lower() else "НЕТ  ") + item)

    print("\n--- не должно быть ---")
    for item in NO_WORK_NOTES + NO_PERSONAL:
        print(("ПЛОХО: попало — " + item) if item in text else "чисто: " + item)

    print("\n--- начало текста ---")
    print(re.sub(r"\s+", " ", text)[:500])


if __name__ == "__main__":
    main()