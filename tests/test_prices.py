"""Проверка цен в ответах ИИ: выдуманная цифра не должна уйти клиенту."""

from app.ai import prices


def test_price_list_parsed():
    """Прайс разбирается в номера и цены, включая хитрые ячейки."""
    rows = prices.load()
    assert rows[19] == 1680 and rows[7] == 800  # обычные цены
    assert rows[54] == 2000  # в прайсе «от 2000» — сумма есть
    assert rows[53] is None  # «10% от суммы сметы» — сравнивать нечего


def test_price_with_position_is_ok():
    assert prices.check("Монтаж стеновой доски — 1 680 ₽/м² (прайс, поз. 19)") == []


def test_price_without_position_is_bad():
    problems = prices.check("Обшивка стен вагонкой стоит примерно 1 680 ₽ за метр.")
    assert problems and "без номера позиции" in problems[0]


def test_price_not_matching_the_list_is_bad():
    """Модель назвала позицию, а цену взяла свою — так и уходит выдуманная цифра."""
    problems = prices.check("Монтаж потолка — 3 500 ₽/м² (прайс, поз. 21)")
    assert problems and "не совпадает с прайсом" in problems[0]


def test_position_outside_the_list_is_bad():
    problems = prices.check("Демонтаж печи — 4 000 ₽ (прайс, поз. 99)")
    assert problems and "нет в прайсе" in problems[0]


def test_total_for_the_object_is_bad():
    """Итог по объекту проект обещать не должен: сначала нужны размеры и смета."""
    assert prices.check("1 680 ₽/м² (поз. 19), за 10 м² — 16 800 ₽")


def test_several_prices_and_positions_are_ok():
    text = "Демонтаж стеновой доски — 800 ₽/м² (поз. 7), монтаж — 1 680 ₽/м² (поз. 19)"
    assert prices.check(text) == []


def test_price_is_compared_to_the_number_not_to_the_work():
    """Граница проверки: сходится ли цифра с прайсом, а не к какой работе её отнесли.

    «4 000 ₽ (поз. 5)» проходит: 4000 — настоящая цена позиции 5 (демонтаж печи), хотя работу
    в ответе назвали другую. У позиции 8 цена 2400, поэтому та же цифра рядом с ней — отбой.
    За смысл ответа отвечает модель и FAQ, проверка ловит выдуманные числа.
    """
    assert prices.check("Демонтаж полков — 4 000 ₽/м² (прайс, поз. 5)") == []
    assert prices.check("Демонтаж полков — 4 000 ₽/м² (прайс, поз. 8)")


def test_answer_without_prices_is_ok():
    assert prices.check("Демонтаж делаем до монтажа, по регламенту п. 2.1.") == []


def test_position_54_with_from_is_ok():
    """Замер по области в прайсе записан как «от 2 000» — так отвечать можно."""
    assert prices.check("Выезд на замер по области — от 2 000 ₽ (прайс, поз. 54)") == []


def test_percent_has_nothing_to_compare():
    assert prices.check("Составление сметы, плана и договора — 10% от суммы сметы (поз. 53)") == []


def test_is_safe_mirrors_check():
    assert prices.is_safe("Работы — 1 680 ₽/м² (поз. 19)") is True
    assert prices.is_safe("Работы — 1 680 ₽/м²") is False


def test_unreadable_price_list_blocks_priced_answers(monkeypatch):
    """Прайс не разобрался — проверка не молчит и не пропускает цену мимо себя.

    Так бывает, если у таблицы в price.md поменялся формат: тогда сверить цифру не с чем,
    и без этого правила выдуманная цена ушла бы клиенту.
    """
    monkeypatch.setattr(prices, "load", lambda: {})
    assert prices.check("Монтаж — 1 680 ₽/м² (поз. 19)")
    assert prices.check("Демонтаж делаем до монтажа, по регламенту п. 2.1.") == []
