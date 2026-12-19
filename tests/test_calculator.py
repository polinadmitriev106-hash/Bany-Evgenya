"""Калькулятор стоимости: парсинг прайса, объёмы, суммы, страница."""

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: F401  (тип для читателя)

from app.web import calculator
from app.web.main import create_app


@pytest.fixture(autouse=True)
def _clear_cache():
    calculator.load_prices.cache_clear()
    yield
    calculator.load_prices.cache_clear()


@pytest.fixture
async def client(settings, session_factory):
    app = create_app(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 follow_redirects=True) as c:
        yield c


def test_prices_come_from_knowledge_base():
    prices = calculator.load_prices()
    # 54 позиции в прайсе: у 53-й цена в процентах, у 54-й «от 2000» — в словарь они не попадают
    assert len(prices) == 52
    # те же числа, что у бота: источник один — app/ai/knowledge/price.md
    assert prices[11]["price"] == 4368      # монтаж пола
    assert prices[29]["price"] == 640       # пропитка полков после сведения прайса
    assert prices[16]["price"] == 19000     # можжевеловое панно
    assert prices[2]["unit"] == "услуга"


def test_percent_position_is_skipped():
    """Позиция «10% от суммы сметы» не суммируется в рублях и в прайс-словарь не попадает."""
    assert 53 not in calculator.load_prices()


def test_visit_position_is_a_range_and_not_summed():
    """Поз. 54 «от 2000» — диапазон: в смету калькулятора не попадает, как и процентная поз. 53."""
    assert 54 not in calculator.load_prices()


def test_areas_from_dimensions():
    form = calculator.parse_form({})
    area = calculator.areas(form)
    assert area["p_floor"] == round(2.5 * 2.0, 2)
    assert area["p_ceiling"] == round(2.5 * 2.0, 2)
    assert area["p_walls"] == round(2 * (2.5 + 2.0) * 2.2, 2)
    assert area["r_floor"] == 0  # комната отдыха по умолчанию нулевая


def test_default_estimate():
    """Набор по умолчанию: парная 2,5×2×2,2, полки 6 м².

    Сумма зафиксирована как контрольная точка: если прайс или формула поедут,
    тест это покажет.
    """
    result = calculator.compute(calculator.parse_form({}))
    assert result["total"] == 187_032
    positions = {line["pos"] for line in result["lines"]}
    assert {11, 12, 14, 15, 17, 19, 20, 27, 29, 32, 34, 40, 51, 46, 2} == positions
    # каждая строка ссылается на позицию прайса — правило проекта
    assert all("pos" in line and line["sum"] > 0 for line in result["lines"])


def test_each_line_is_position_times_price():
    form = calculator.parse_form({"calc": "1", "w_p_floor": "1", "p_len": "2", "p_wid": "2", "p_hgt": "2"})
    result = calculator.compute(form)
    assert len(result["lines"]) == 1
    line = result["lines"][0]
    assert line["pos"] == 11 and line["qty"] == 4.0 and line["price"] == 4368
    assert line["sum"] == 4 * 4368


def test_unchecking_everything_gives_zero():
    form = calculator.parse_form({"calc": "1"})  # маркер есть, галочек нет
    assert calculator.compute(form)["total"] == 0


def test_manual_volumes_are_used():
    form = calculator.parse_form({"calc": "1", "w_p_shelves": "1", "shelves": "10"})
    result = calculator.compute(form)
    assert result["lines"][0]["qty"] == 10.0
    assert result["total"] == 10 * 5200


def test_values_are_clamped():
    form = calculator.parse_form({"calc": "1", "p_len": "999", "p_wid": "-5", "shelves": "abc",
                                  "zones": "-3"})
    assert form["p_len"] == 30.0     # верхняя граница
    assert form["p_wid"] == 0.0      # отрицательное — в ноль
    assert form["shelves"] == 0.0    # не число — в ноль
    assert form["zones"] == 0.0


def test_query_round_trip():
    form = calculator.parse_form({"calc": "1", "w_door": "1", "shelves": "8"})
    again = calculator.parse_form(dict(pair.split("=", 1) for pair in calculator.as_query(form).split("&")))
    assert again["w_door"] is True
    assert again["w_p_floor"] is False
    assert again["shelves"] == 8.0


async def test_calculator_page(client):
    r = await client.get("/calculator")
    assert r.status_code == 200
    assert "Сколько стоит отделка бани" in r.text
    assert "187 032" in r.text                 # сумма по умолчанию
    assert "поз. 11" in r.text                 # ссылка на позицию прайса
    assert "не заменяет смету" in r.text       # честная оговорка
    assert 'class="crumbs"' in r.text


async def test_calculator_with_query(client):
    r = await client.get("/calculator?calc=1&w_p_floor=1&p_len=2&p_wid=2&p_hgt=2")
    assert r.status_code == 200
    assert "17 472" in r.text


async def test_calculator_in_sitemap(client):
    sitemap = (await client.get("/sitemap.xml")).text
    assert "/calculator" in sitemap


async def test_estimate_endpoint(client):
    """Мини-расчёт на главной считается тем же кодом, что полный калькулятор."""
    r = await client.get("/calculator/estimate?p_len=2.5&p_wid=2&p_hgt=2.2&shelves=6")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] == 187_032
    assert data["lines"] == 15

    # другая комната — другая сумма, и она совпадает с полным калькулятором
    r2 = await client.get("/calculator/estimate?p_len=4&p_wid=3&p_hgt=2.5&shelves=0")
    assert r2.json()["total"] > data["total"]


async def test_estimate_rejects_garbage(client):
    r = await client.get("/calculator/estimate?p_len=abc&p_wid=-5&p_hgt=&shelves=999")
    assert r.status_code == 200
    assert r.json()["total"] >= 0  # значения зажимаются, сервер не падает


# ---------------------------------------------------------------- бот


async def test_bot_calculator_flow(env):
    """Кнопка «Калькулятор» в боте: четыре шага и та же сумма, что на сайте."""
    from tests import tg

    _, feed, rec, _ = env

    await feed(tg.message(text="/calculator"))
    assert any("длина в метрах" in t for t in rec.texts())

    await feed(tg.message(text="2,5"))
    await feed(tg.message(text="2"))
    await feed(tg.message(text="2,2"))
    await feed(tg.message(text="6"))

    last = rec.texts()[-1]
    assert "187 032" in last                      # совпадает с сайтом
    assert "Работы без материалов" in last
    # сайт ещё не опубликован (BASE_URL = http://testserver): вместо битой ссылки — заявка
    assert "/order" in last and "testserver" not in last


async def test_bot_calculator_links_public_site(env, settings):
    """Сайт опубликован — в ответе настоящая ссылка на полный расчёт."""
    from tests import tg

    _, feed, rec, _ = env
    settings.SITE_URL = "https://banya-master.ru"
    await feed(tg.message(text="/calculator"))
    for value in ("2,5", "2", "2,2", "6"):
        await feed(tg.message(text=value))

    last = rec.texts()[-1]
    assert "https://banya-master.ru/calculator" in last
    assert "/order" not in last


async def test_bot_calculator_validates(env):
    from tests import tg

    _, feed, rec, _ = env
    await feed(tg.message(text="/calculator"))
    await feed(tg.message(text="очень длинная"))
    assert any("Нужно число" in t for t in rec.texts())


async def test_bot_calculator_button_in_menu(env):
    from aiogram.methods import SendMessage

    from tests import tg

    _, feed, rec, _ = env
    await feed(tg.message(text="/start"))
    kb = rec.of(SendMessage)[-1].reply_markup
    buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
    assert "calc" in buttons