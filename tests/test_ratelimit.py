"""Ограничение частоты: форма заявок и демо не должны пускать спам-скрипт."""

import httpx
import pytest
from sqlalchemy import select

from app.models import Lead
from app.services import leads
from app.services.ratelimit import RateLimiter
from app.web.main import create_app


def make_client(app, host: str = "1.2.3.4") -> httpx.AsyncClient:
    """Клиент с заданным адресом: у тестового клиента по умолчанию адрес «testclient»."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(host, 5000)),
                             base_url="http://testserver", follow_redirects=True)


@pytest.fixture
def app(settings, monkeypatch):
    """Приложение без похода в Telegram: тесты следят за счётчиками, а не за уведомлениями."""
    async def fake_notify(settings, lead):
        return True, None

    monkeypatch.setattr(leads, "notify", fake_notify)
    return create_app(settings)


@pytest.fixture
async def client(app):
    async with make_client(app) as c:
        yield c


def test_limiter_lets_through_up_to_limit():
    limiter = RateLimiter(3, 60)
    assert [limiter.allow("1.2.3.4", now=t) for t in (0, 1, 2)] == [True, True, True]
    assert limiter.allow("1.2.3.4", now=3) is False


def test_limiter_forgets_old_requests():
    """Окно скользящее: старые отправки перестают мешать, когда выходят за его границу."""
    limiter = RateLimiter(2, 60)
    assert limiter.allow("1.2.3.4", now=0) is True
    assert limiter.allow("1.2.3.4", now=1) is True
    assert limiter.allow("1.2.3.4", now=2) is False
    assert limiter.allow("1.2.3.4", now=61) is True


def test_limiter_counts_addresses_separately():
    limiter = RateLimiter(1, 60)
    assert limiter.allow("1.2.3.4", now=0) is True
    assert limiter.allow("1.2.3.4", now=1) is False
    assert limiter.allow("5.6.7.8", now=1) is True


def test_limiter_drops_silent_addresses():
    """Молчащие адреса выкидываются: иначе словарь счётчиков рос бы вместе с числом посетителей."""
    limiter = RateLimiter(1, 60)
    limiter.allow("1.2.3.4", now=0)
    limiter.allow("5.6.7.8", now=100)
    assert "1.2.3.4" not in limiter._hits


async def test_form_blocks_spam_from_one_address(client, session):
    """Шестая заявка подряд с одного адреса не создаётся: вместо неё — отказ, а не звонок мастеру."""
    for number in range(5):
        r = await client.post("/order", data={"name": "Евгений", "phone": f"+7912633630{number}"})
        assert r.status_code == 200 and "Заявка отправлена" in r.text
    r = await client.post("/order", data={"name": "Евгений", "phone": "+791263363099"})
    assert r.status_code == 429 and "Слишком много заявок" in r.text
    assert len(list(await session.scalars(select(Lead)))) == 5  # шестой заявки в базе нет


async def test_bot_filling_honeypot_does_not_spend_the_limit(client, session):
    """Скрытое поле заполняют только боты: такие отправки заявок не создают и счётчик не тратят."""
    for _ in range(7):
        r = await client.post("/order", data={"name": "Спам", "phone": "+79126336319",
                                              "website": "http://spam"})
        assert r.status_code == 200 and "Заявка отправлена" in r.text
    r = await client.post("/order", data={"name": "Евгений", "phone": "+79126336319"})
    assert r.status_code == 200 and "Заявка отправлена" in r.text
    assert await session.scalar(select(Lead)) is not None


async def test_limit_is_counted_per_address(app, session):
    """За одним адресом счёт, а соседний посетитель не страдает из-за чужого спама."""
    async with make_client(app, host="1.2.3.4") as spammer:
        for number in range(5):
            await spammer.post("/order", data={"name": "Евгений", "phone": f"+7912633630{number}"})
    async with make_client(app, host="1.2.3.4") as same:
        r = await same.post("/order", data={"name": "Евгений", "phone": "+791263363099"})
        assert r.status_code == 429
    async with make_client(app, host="5.6.7.8") as neighbour:
        r = await neighbour.post("/order", data={"name": "Евгений", "phone": "+791263363098"})
        assert r.status_code == 200 and "Заявка отправлена" in r.text


async def test_demo_blocks_spam_from_one_address(app, settings, client):
    settings.DEMO_MODE = True
    form = {"template": "simple", "aspect": "9:16"}  # без фото форма отвечает ошибкой, но счётчик идёт
    first = await client.post("/demo", data=form)
    assert first.status_code == 400 and "хотя бы одно фото" in first.text
    for _ in range(4):
        assert (await client.post("/demo", data=form)).status_code == 400
    r = await client.post("/demo", data=form)
    assert r.status_code == 429 and "Слишком много запусков" in r.text
    assert (await client.get("/demo")).status_code == 200  # саму страницу по-прежнему открываем
