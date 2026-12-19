"""Собирает единый прайс-лист .xlsx из базы знаний app/ai/knowledge/price.md.

Так таблица не разойдётся с тем, что бот отвечает клиентам: источник один.

Запуск из корня проекта:
    python tools/make_price_xlsx.py
    python tools/make_price_xlsx.py app/ai/knowledge/price.md docs/Прайс-лист.xlsx
"""

import sys
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC = ROOT / "app" / "ai" / "knowledge" / "price.md"
DEFAULT_OUT = ROOT / "docs" / "Прайс-лист (единый).xlsx"


def parse(text: str) -> tuple[list[dict], list[str]]:
    """Разбирает markdown-прайс: группы (##), разделы (###) и позиции (таблицы)."""
    group, section = "", ""
    rows: list[dict] = []
    notes: list[str] = []

    for line in text.splitlines():
        line = line.strip()
        if line.startswith("## Примечания"):
            group = "NOTES"
            continue
        if line.startswith("## "):
            group, section = line[3:].strip(), ""
            continue
        if line.startswith("### "):
            section = line[4:].strip()
            continue
        if group == "NOTES":
            if line.startswith("- "):
                notes.append(line[2:].strip())
            continue
        if not line.startswith("|") or line.startswith("| №") or set(line) <= set("|-: "):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) != 4 or not cells[0].isdigit():
            continue
        rows.append({"group": group, "section": section, "num": int(cells[0]),
                     "name": cells[1], "unit": cells[2], "price": cells[3]})
    return rows, notes


def build(rows: list[dict], notes: list[str]) -> openpyxl.Workbook:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Прайс-лист"

    thin = Side(style="thin", color="D8D2C6")
    head_fill = PatternFill("solid", fgColor="354B3D")
    group_fill = PatternFill("solid", fgColor="EDEAE3")

    ws["A1"] = "Прайс-лист на работы по внутренней отделке бань"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Цены только за работы. Материалы считаются отдельно."
    ws["A2"].font = Font(size=10, color="68746A")
    ws.merge_cells("A1:D1")
    ws.merge_cells("A2:D2")

    header_row = 4
    for col, title in enumerate(("№", "Наименование", "Ед. изм.", "Цена, ₽"), start=1):
        c = ws.cell(row=header_row, column=col, value=title)
        c.font = Font(bold=True, color="FFFFFF", size=11)
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = Border(bottom=thin)

    row = header_row + 1
    current_group = current_section = None

    for item in rows:
        if item["group"] != current_group:
            current_group = item["group"]
            ws.cell(row=row, column=1, value=current_group).font = Font(bold=True, size=12)
            for col in range(1, 5):
                ws.cell(row=row, column=col).fill = group_fill
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
            row += 1
            current_section = None
        if item["section"] and item["section"] != current_section:
            current_section = item["section"]
            ws.cell(row=row, column=1, value=current_section).font = Font(bold=True, size=11)
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
            row += 1

        ws.cell(row=row, column=1, value=item["num"]).alignment = Alignment(horizontal="center")
        ws.cell(row=row, column=2, value=item["name"]).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=row, column=3, value=item["unit"]).alignment = Alignment(horizontal="center")
        ws.cell(row=row, column=4, value=item["price"]).alignment = Alignment(horizontal="right", vertical="top")
        for col in range(1, 5):
            ws.cell(row=row, column=col).border = Border(bottom=thin)
        row += 1

    row += 1
    ws.cell(row=row, column=1, value="Примечания").font = Font(bold=True, size=12)
    row += 1
    for note in notes:
        ws.cell(row=row, column=1, value="• " + note).alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        row += 1

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 74
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 12
    ws.freeze_panes = f"A{header_row + 1}"
    ws.sheet_view.showGridLines = False
    return wb


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SRC
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUT
    rows, notes = parse(src.read_text(encoding="utf-8"))
    if len(rows) < 50:
        sys.exit(f"похоже, прайс разобрался неверно: позиций {len(rows)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    build(rows, notes).save(out)
    print(f"записано: {out} | позиций: {len(rows)} | примечаний: {len(notes)}")


if __name__ == "__main__":
    main()