"""Достаёт текст из исходных документов: .docx и .xlsx — без внешних библиотек для docx.

Нужно, чтобы перенести условия договора и цены в базу знаний бота, не открывая Word и Excel.
docx — это ZIP с word/document.xml; xlsx читается openpyxl.

Запуск из корня проекта:
    python tools/extract_sources.py docx "Договор на внутреннюю отделку бани.docx"
    python tools/extract_sources.py xlsx "Прайс-лист с договором.xlsx"
"""

import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def from_docx(path: Path) -> None:
    """Печатает абзацы документа по одному в строку."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    for para in root.iter(f"{W}p"):
        parts = []
        for node in para.iter():
            if node.tag == f"{W}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{W}tab":
                parts.append("\t")
            elif node.tag == f"{W}br":
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            print(line)


def from_xlsx(path: Path) -> None:
    """Печатает строки листа: «№ | наименование | ед. | цена»."""
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    for ws in wb.worksheets:
        print(f"--- лист: {ws.title} ({ws.max_row}×{ws.max_column})")
        for row in ws.iter_rows(values_only=True):
            cells = ["" if c is None else re.sub(r"\s+", " ", str(c).strip()) for c in row]
            if any(cells):
                print(" | ".join(cells))


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit("формат: python tools/extract_sources.py {docx|xlsx} <файл>")
    kind, path = sys.argv[1], Path(sys.argv[2])
    if not path.is_file():
        sys.exit(f"файл не найден: {path}")
    if kind == "docx":
        from_docx(path)
    elif kind == "xlsx":
        from_xlsx(path)
    else:
        sys.exit("первый аргумент — docx или xlsx")


if __name__ == "__main__":
    main()