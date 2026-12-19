"""Проверка цен в ответах ИИ по прайсу.

Правило проекта: цену называть только с номером позиции прайса. Оно написано в промпте,
но промпт — не гарантия: модель можно уговорить, и клиенту уйдёт выдуманная цифра.
Поэтому ответ модели проверяется кодом, и если цена не сходится с прайсом, клиент
получает ответ по FAQ — он собирается из тех же данных прайса.

Проверка нарочно строгая: принимаем только точное совпадение числа с ценой упомянутой
позиции. Ответ «1 680 ₽/м² (поз. 19), за 10 м² — 16 800 ₽» будет заменён ответом по FAQ:
итоговую стоимость по объекту проект и так обещать не должен.
"""

import logging
import re
from functools import lru_cache

from app.ai import knowledge

log = logging.getLogger(__name__)

# Сколько символов между ценой и номером позиции считаем «рядом». Модель пишет источник
# сразу за цифрой: «1 680 ₽/м² (прайс, поз. 19)». Полсотни символов хватает на такую
# вставку, но не даёт связать цену с позицией из соседнего абзаца.
NEAR = 60

# строка прайса: | 19 | Монтаж стеновой доски со скрытым крепежом | м2 | 1680 |
# \s покрывает и обычный пробел, и неразрывный, которым разделяют разряды в прайсе
PRICE_ROW = re.compile(r"^\|\s*(\d{1,3})\s*\|[^|]*\|[^|]*\|\s*([^|]+?)\s*\|\s*$")
# цена в ответе: 1 680 ₽, 1680 руб, 25 000 рублей
MONEY = re.compile(r"(\d[\d\s]*)\s*(?:₽|руб\b|руб\.|рублей)")
# ссылка на позицию прайса: «поз. 19», «позиция 19», «№ 19»
POSITION = re.compile(r"(?:поз\.?|позици[яию]|№)\s*(\d{1,3})", re.IGNORECASE)
# цена-сумма в прайсе: «1680», «от 2000». «10% от суммы сметы» — не сумма: сравнивать нечего
SUM_IN_CELL = re.compile(r"^(?:от\s*)?(\d[\d\s]*)$")


def digits(value: str) -> int:
    """«1 680» -> 1680: в прайсе и в ответах разделитель разрядов — пробел или неразрывный."""
    return int(re.sub(r"[^\d]", "", value) or 0)


def cell_price(cell: str) -> int | None:
    """Цена из ячейки прайса. None — цена не в рублях (например, «10% от суммы сметы»)."""
    row = SUM_IN_CELL.match(cell.strip())
    return digits(row.group(1)) if row else None


@lru_cache(maxsize=1)
def load() -> dict[int, int | None]:
    """Позиции прайса: номер -> цена в рублях (None, если цена не сумма).

    Пусто, если прайса нет или он не разобрался: тогда проверять не по чему.
    """
    result: dict[int, int | None] = {}
    path = knowledge.KNOWLEDGE_DIR / "price.md"
    if not path.is_file():
        log.warning("Прайс: нет файла %s", path)
        return result
    for line in path.read_text(encoding="utf-8").splitlines():
        row = PRICE_ROW.match(line)
        if row and row.group(2).strip() not in {"№", "Ед. изм."}:
            result[int(row.group(1))] = cell_price(row.group(2))
    if not result:
        log.warning("Прайс: не разобрал ни одной позиции — цены в ответах не проверяю")
    return result


def check(answer: str) -> list[str]:
    """Что не так с ценами в ответе. Пустой список — всё сходится с прайсом."""
    prices = load()
    if not prices:
        # Прайс не разобрался: файла нет или у таблицы изменился формат. Молчать нельзя —
        # тогда цену не с чем сверить, и выдуманная цифра уйдёт клиенту. Пусть лучше ответит FAQ.
        return ["прайс не разобрался, сверить цену не с чем"] if MONEY.search(answer) else []
    problems: list[str] = []
    for money in MONEY.finditer(answer):
        value = digits(money.group(1))
        left, right = max(0, money.start() - NEAR), min(len(answer), money.end() + NEAR)
        mentioned = {int(pos.group(1)) for pos in POSITION.finditer(answer, left, right)}
        if not mentioned:
            problems.append(f"цена {value} названа без номера позиции")
            continue
        known = {number: prices[number] for number in sorted(mentioned) if number in prices}
        if not known:
            problems.append(f"позиции {sorted(mentioned)} нет в прайсе (цена {value})")
            continue
        comparable = {number: price for number, price in known.items() if price is not None}
        if not comparable:
            continue  # цена позиции не в рублях (например, процент от сметы) — сравнивать нечего
        if value not in comparable.values():
            problems.append(f"цена {value} не совпадает с прайсом {comparable}")
    return problems


def is_safe(answer: str) -> bool:
    """Можно ли отдавать этот ответ клиенту."""
    return not check(answer)
