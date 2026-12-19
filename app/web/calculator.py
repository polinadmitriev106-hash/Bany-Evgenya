"""Калькулятор стоимости работ по внутренней отделке бани.

Считает строго по прайсу: каждая строка — одна позиция прайс-листа с её ценой
и единицей измерения. Никаких «пакетов» и наценок: цена берётся из того же
файла, что читает бот (app/ai/knowledge/price.md), поэтому разойтись они не могут.

Объёмы работ выводятся из размеров помещений там, где связь однозначная:
площадь пола, потолка и стен. Остальное (полки, экран, камень) вводится вручную.

Материалы в расчёт НЕ входят: по прайсу цены только за работы.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PRICE_FILE = Path(__file__).resolve().parent.parent / "ai" / "knowledge" / "price.md"

# ---------------------------------------------------------------- прайс


@lru_cache(maxsize=1)
def load_prices() -> dict[int, dict]:
    """{номер позиции: {"name", "unit", "price"}} из базы знаний."""
    text = PRICE_FILE.read_text(encoding="utf-8")
    prices: dict[int, dict] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|") or set(line) <= set("|-: "):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) != 4 or not cells[0].isdigit():
            continue
        price = re.sub(r"\D", "", cells[3]) if cells[3].isdigit() else ""
        if not price:
            continue  # «10% от суммы сметы» — не суммируется
        prices[int(cells[0])] = {"name": cells[1], "unit": cells[2], "price": int(price)}
    return prices


def price_of(position: int) -> int:
    return load_prices()[position]["price"]


# В прайсе единицы записаны по-простому («м2», «п.м»). На сайте показываем аккуратно.
UNIT_LABELS = {
    "м2": "м²",
    "п.м": "п. м",
    "компл.": "комплект",
    "зона освещения": "зона",
}
UNIT_FORMS = {"м²": "м²", "шт": "шт", "услуга": "услуга", "п. м": "п. м",
              "комплект": "комплект", "зона": "зона", "% от суммы сметы": "%"}


def unit_label(unit: str) -> str:
    return UNIT_LABELS.get(unit, unit)


# ---------------------------------------------------------------- помещения

# ключ, подпись, значения по умолчанию (м)
ROOMS = [
    ("p", "Парная", (2.5, 2.0, 2.2)),
    ("m", "Моечная", (1.8, 1.5, 2.2)),
    ("r", "Комната отдыха", (0.0, 0.0, 0.0)),
]


def areas(form: dict) -> dict:
    """Площади по помещениям: пол, потолок, стены. Стены — периметр × высота."""
    result = {}
    for key, _title, _default in ROOMS:
        length = form.get(f"{key}_len", 0.0)
        width = form.get(f"{key}_wid", 0.0)
        height = form.get(f"{key}_hgt", 0.0)
        floor = length * width
        walls = 2 * (length + width) * height
        result[f"{key}_floor"] = floor
        result[f"{key}_ceiling"] = floor
        result[f"{key}_walls"] = walls
    return result


# ---------------------------------------------------------------- работы
# qty — как получить объём: имя площади, "shelves"/"screen"/"stone"/"zones" — вручную,
# "one" — штука (1 шт). По умолчанию включено то, что чаще всего берут под ключ.


@dataclass(frozen=True)
class Work:
    key: str
    position: int
    title: str
    qty: str
    group: str
    checked: bool = False
    hint: str = ""


WORKS: list[Work] = [
    # Парная — пол
    Work("p_floor", 11, "Пол: каркас, утепление, паро- и гидроизоляция, доска, пропитка",
         "p_floor", "Парная: пол и потолок", checked=True),
    Work("p_ceil_frame", 12, "Потолочный каркас с утеплением и фольгированием",
         "p_ceiling", "Парная: пол и потолок", checked=True),
    Work("p_ceil_board", 14, "Монтаж потолочной доски", "p_ceiling", "Парная: пол и потолок", checked=True),
    Work("p_ceil_paint", 15, "Пропитка потолка защитным составом",
         "p_ceiling", "Парная: пол и потолок", checked=True),
    # Парная — стены
    Work("p_wall_frame", 17, "Стеновой каркас с утеплением, пароизоляцией и фольгой",
         "p_walls", "Парная: стены", checked=True),
    Work("p_wall_board", 19, "Монтаж стеновой доски, скрытый крепёж",
         "p_walls", "Парная: стены", checked=True),
    Work("p_wall_paint", 20, "Пропитка стен защитным составом", "p_walls", "Парная: стены", checked=True),
    # Полки
    Work("p_shelves", 27, "Монтаж полков и подспинников", "shelves", "Полки",
         checked=True, hint="Площадь полков в парной, м²"),
    Work("p_shelves_paint", 29, "Пропитка полков и подспинников маслом", "shelves", "Полки",
         checked=True, hint="Та же площадь, что у монтажа полков"),
    # Печь
    Work("stove", 32, "Монтаж печи", "one", "Печь и печной угол", checked=True),
    Work("chimney", 34, "Монтаж дымохода", "one", "Печь и печной угол", checked=True),
    Work("screen", 35, "Огнеупорный экран", "screen", "Печь и печной угол",
         hint="Площадь экрана, м²"),
    Work("stone", 36, "Облицовка натуральным камнем (рваный камень)", "stone", "Печь и печной угол",
         hint="Площадь облицовки, м²"),
    # Вентиляция
    Work("vent_kubastu", 40, "Вентиляция КуБасту внутри парной", "one", "Вентиляция", checked=True),
    Work("vent_breath", 41, "Вентиляция «Второе дыхание» с кнопкой", "one", "Вентиляция"),
    # Моечная
    Work("m_floor", 10, "Монтаж напольного трапа в моечной", "m_floor", "Моечная"),
    Work("m_walls", 19, "Обшивка стен моечной доской", "m_walls", "Моечная"),
    # Прочее
    Work("electric", 51, "Услуги электрика", "zones", "Прочее",
         checked=True, hint="Зон освещения"),
    Work("door", 46, "Монтаж дверного блока с обналичниками", "one", "Прочее", checked=True),
    Work("trash", 2, "Вывоз мусора", "one", "Прочее", checked=True),
]

GROUPS = ["Парная: пол и потолок", "Парная: стены", "Полки", "Печь и печной угол",
          "Вентиляция", "Моечная", "Прочее"]

DEFAULT_SHELVES = 6.0


def _qty(work: Work, form: dict, area: dict) -> float:
    if work.qty == "one":
        return 1.0
    if work.qty in area:
        return round(area[work.qty], 2)
    if work.qty == "shelves":
        return round(form.get("shelves", DEFAULT_SHELVES), 2)
    if work.qty in ("screen", "stone", "zones"):
        return round(form.get(work.qty, 0.0), 2)
    return 0.0


def money(value: int) -> str:
    """3240000 -> «3 240 000». Одна запись суммы на сайт и в бота."""
    return f"{value:,}".replace(",", " ")


def num_text(qty: float) -> str:
    """5.0 -> «5», 19.8 -> «19,8»."""
    return str(int(qty)) if float(qty).is_integer() else f"{qty:g}".replace(".", ",")


_rub = money
_qty_text = num_text


def compute(form: dict) -> dict:
    """Считает смету. Возвращает строки, итог и площади."""
    area = areas(form)
    lines, total = [], 0
    for work in WORKS:
        if not form.get(f"w_{work.key}"):
            continue
        qty = _qty(work, form, area)
        if qty <= 0:
            continue
        prices = load_prices()
        if work.position not in prices:
            continue
        price = prices[work.position]["price"]
        # «услуга» (вывоз мусора) — штука, но в прайсе это услуга целиком
        unit = unit_label(prices[work.position]["unit"])
        line_sum = round(qty * price)
        lines.append({"pos": work.position, "title": work.title, "unit": unit,
                      "qty": qty, "qty_text": _qty_text(qty), "price": price,
                      "price_text": _rub(price), "sum": line_sum, "key": work.key})
        total += line_sum
    return {"lines": lines, "total": total, "area": {k: round(v, 2) for k, v in area.items()}}


# ---------------------------------------------------------------- разбор формы

LIMITS = {"len": (0.0, 30.0), "wid": (0.0, 30.0), "hgt": (0.0, 5.0)}


def _num(raw: str | None, low: float, high: float, default: float = 0.0) -> float:
    """Параметра нет — берём значение по умолчанию; есть, но пустой или мусор — 0."""
    if raw is None:
        return default
    if str(raw).strip() == "":
        return 0.0
    try:
        value = float(str(raw).replace(",", "."))
    except ValueError:
        return 0.0
    return min(max(value, low), high)


def parse_form(params) -> dict:
    """Собирает значения формы из query: размеры помещений, объёмы, галочки работ."""
    form: dict = {}
    for key, _title, (dl, dw, dh) in ROOMS:
        form[f"{key}_len"] = _num(params.get(f"{key}_len"), *LIMITS["len"], default=dl)
        form[f"{key}_wid"] = _num(params.get(f"{key}_wid"), *LIMITS["wid"], default=dw)
        form[f"{key}_hgt"] = _num(params.get(f"{key}_hgt"), *LIMITS["hgt"], default=dh)

    form["shelves"] = _num(params.get("shelves"), 0.0, 60.0, default=DEFAULT_SHELVES)
    form["screen"] = _num(params.get("screen"), 0.0, 40.0)
    form["stone"] = _num(params.get("stone"), 0.0, 60.0)
    form["zones"] = _num(params.get("zones"), 0.0, 40.0, default=2)

    # Галочки. Маркер calc=1 означает, что форму уже отправляли: тогда снимаем все
    # неотмеченные работы, включая те, что по умолчанию были включены. Без маркера
    # (первый заход на /calculator) берём набор по умолчанию.
    sent = params.get("calc") == "1"
    for work in WORKS:
        form[f"w_{work.key}"] = (params.get(f"w_{work.key}") == "1") if sent else work.checked
    return form


def as_query(form: dict) -> str:
    """Обратно в строку запроса — для ссылки «поделиться расчётом»."""
    parts = ["calc=1"]
    for work in WORKS:
        if form.get(f"w_{work.key}"):
            parts.append(f"w_{work.key}=1")
    for name in ("shelves", "screen", "stone", "zones"):
        parts.append(f"{name}={form.get(name, 0)}")
    for key, _title, _default in ROOMS:
        for dim in ("len", "wid", "hgt"):
            parts.append(f"{key}_{dim}={form.get(f'{key}_{dim}', 0)}")
    return "&".join(parts)


def work_groups(form: dict) -> list[dict]:
    """Работы, сгруппированные для формы: что включено, как зависит объём."""
    result = []
    for group in GROUPS:
        items = []
        for work in WORKS:
            if work.group != group:
                continue
            prices = load_prices()
            if work.position not in prices:
                continue
            items.append({"key": work.key, "pos": work.position, "title": work.title,
                          "unit": unit_label(prices[work.position]["unit"]),
                          "price": _rub(prices[work.position]["price"]),
                          "checked": bool(form.get(f"w_{work.key}")), "hint": work.hint,
                          "manual": work.qty in ("shelves", "screen", "stone", "zones")})
        if items:
            result.append({"group": group, "items": items})
    return result