"""Статьи и «Где работаем»: страницы открываются, а цены сходятся с прайсом.

Главная проверка здесь — контрольная сумма: каждая цена в статье обязана совпасть
с прайсом, быть написанной в тексте и стоять рядом со ссылкой на номер позиции.
Правило проекта — цену без номера позиции не называть, и путать позиции нельзя
(см. «Передача проекта», п. 5.2: перепутанная позиция уехала бы в каждую смету).
"""

import re

import httpx
import pytest

from app.ai import knowledge
from app.web import articles, routes
from app.web.calculator import load_prices
from app.web.main import create_app


@pytest.fixture
async def client(settings, session_factory):
    routes.admin.attempts.clear()
    app = create_app(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 follow_redirects=True) as c:
        yield c


def plain(html: str) -> str:
    """HTML без тегов — чтобы искать текст, а не разметку."""
    return re.sub(r"<[^>]+>", "", html).replace("&nbsp;", " ")


def text_of(article: dict) -> str:
    """Весь текст статьи (без вёрстки) одной строкой."""
    parts = [article.get("title", ""), article.get("seo_title", ""),
             article.get("description", ""), article.get("lead", "")]
    for section in article["sections"]:
        parts.append(section["heading"])
        parts.extend(section.get("paragraphs", ()))
        parts.extend(section.get("bullets", ()))
    return "\n".join(parts)


def name_of(article: dict) -> str:
    return article.get("slug", "area")


async def test_articles_index(client):
    r = await client.get("/articles")
    assert r.status_code == 200
    assert "Статьи об отделке бань" in plain(r.text)
    for article in articles.ARTICLES:
        assert f'/articles/{article["slug"]}' in r.text


async def test_every_article_opens(client):
    for article in articles.ARTICLES:
        r = await client.get(f'/articles/{article["slug"]}')
        assert r.status_code == 200, article["slug"]
        text = plain(r.text)
        assert article["title"] in text and article["lead"] in text
        assert "Источники" in text
        assert '"@type": "Article"' in r.text
        # перелинковка ведёт только на существующие статьи
        for other in articles.related(article):
            assert f'/articles/{other["slug"]}' in r.text


async def test_unknown_article_is_404(client):
    r = await client.get("/articles/net-takoy-stati", headers={"accept": "text/html"})
    assert r.status_code == 404
    assert "Такой страницы нет" in r.text


async def test_area_page(client):
    r = await client.get("/gde-rabotaem")
    assert r.status_code == 200
    text = plain(r.text)
    assert "Екатеринбург" in text and "Свердловская область" in text
    assert "бесплатно" in text
    # это не статья: своя разметка, без Article
    assert '"@type": "Article"' not in r.text
    assert '"@type": "BreadcrumbList"' in r.text


async def test_footer_links_to_new_pages(client):
    html = (await client.get("/")).text
    assert 'href="/articles"' in html and 'href="/gde-rabotaem"' in html


async def test_prices_match_price_list():
    """Цена и позиция в статье совпадают с прайсом, и цена написана в тексте."""
    prices = load_prices()
    for article in articles.ARTICLES:
        text = text_of(article)
        assert article["prices"], f'{article["slug"]}: нет ни одной цены со ссылкой на позицию'
        for position, price in article["prices"]:
            row = prices.get(position)
            assert row is not None, f'{article["slug"]}: позиции {position} нет в прайсе'
            assert row["price"] == price, (
                f'{article["slug"]}: поз. {position} — в прайсе {row["price"]} ₽, в статье {price} ₽')
            # как цена выглядит в тексте: 5280 -> «5 280»
            written = f"{price:,}".replace(",", " ")
            assert written in text, f'{article["slug"]}: цена {written} ₽ не написана в тексте'
            assert f"поз. {position}" in text, f'{article["slug"]}: нет ссылки на поз. {position}'


def test_positions_mentioned_in_articles_exist():
    """Если статья ссылается на позицию, она должна быть в прайсе — даже если цена диапазоном.

    Проверка выше сверяет только числовые цены: поз. 54 «от 2000» в словарь калькулятора
    не попадает, и без этого теста ссылка на неё осталась бы непроверенной.
    """
    base = knowledge.load()
    for article in [*articles.ARTICLES, articles.AREA]:
        for position in re.findall(r"поз\. (\d+)", text_of(article)):
            assert f"| {position} |" in base, f"{name_of(article)}: поз. {position} нет в прайсе"


async def test_no_invented_claims():
    """Правило проекта: ни опыта в годах, ни количества объектов, ни отзывов, ни «лучших цен»."""
    forbidden = ["лет опыта", "год опыта", "более 100", "более 50", "более 20 бань",
                 "лучшие цены", "самые низкие цены", "гарантия 5 лет", "гарантия 10 лет",
                 "отзывы клиентов", "наши клиенты говорят"]
    for article in [*articles.ARTICLES, articles.AREA]:
        text = text_of(article).lower()
        for phrase in forbidden:
            assert phrase not in text, f"{name_of(article)}: выдуманное обещание «{phrase}»"


async def test_articles_are_in_sitemap(client):
    r = await client.get("/sitemap.xml")
    assert r.status_code == 200
    assert "/articles<" in r.text and "/gde-rabotaem<" in r.text
    for article in articles.ARTICLES:
        assert f'/articles/{article["slug"]}<' in r.text


async def test_articles_are_indexable(client):
    """Статьи не должны попасть в Disallow — иначе смысла в них нет."""
    r = await client.get("/robots.txt")
    assert r.status_code == 200
    assert "Disallow: /articles" not in r.text
