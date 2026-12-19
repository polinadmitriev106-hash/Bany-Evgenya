"""Заявки на замер: форма на сайте /order и сценарий /order в боте."""

import httpx
import pytest
from sqlalchemy import select

from app.models import Lead, LeadStatus
from app.services import leads
from app.web.main import create_app
from tests import tg


@pytest.fixture
async def client(settings, session_factory, monkeypatch):
    """Веб-клиент с отключённым уведомлением: в тестах в Telegram не ходим."""
    async def fake_notify(settings, lead):
        return True, None

    monkeypatch.setattr(leads, "notify", fake_notify)
    app = create_app(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 follow_redirects=True) as c:
        yield c


async def test_order_page_opens(client):
    r = await client.get("/order")
    assert r.status_code == 200
    assert "Расскажите про вашу баню" in r.text and 'name="phone"' in r.text
    assert "политика конфиденциальности" in r.text  # текст про данные под формой
    assert 'class="crumbs"' in r.text  # хлебные крошки


async def test_form_redirects_to_thanks(client, session):
    """После отправки — отдельная страница «спасибо», а не тот же экран с сообщением."""
    r = await client.post("/order", data={"name": "Евгений", "phone": "+7 912 633-63-19"})
    assert r.status_code == 200 and "/order/thanks" in str(r.url)
    lead = await session.scalar(select(Lead))
    assert lead is not None


async def test_thanks_page(client):
    r = await client.get("/order/thanks?phone=%2B79126336319")
    assert r.status_code == 200
    assert "Заявка отправлена" in r.text
    assert 'name="robots" content="noindex' in r.text  # в поиск не отдаём
    assert "+79126336319" in r.text


async def test_form_creates_lead(client, session):
    r = await client.post("/order", data={"name": "Евгений", "phone": "+7 912 633-63-19",
                                          "comment": "парная 2×2,5 м, стены из бревна, печь электрическая"})
    assert r.status_code == 200 and "Заявка отправлена" in r.text
    lead = await session.scalar(select(Lead))
    assert lead.name == "Евгений" and lead.source == "site" and lead.status == LeadStatus.new
    assert lead.notified is True
    assert "бревна" in lead.comment


async def test_form_rejects_short_phone(client, session):
    r = await client.post("/order", data={"name": "Евгений", "phone": "123"})
    assert r.status_code == 400 and "Проверьте номер телефона" in r.text
    assert await session.scalar(select(Lead)) is None


async def test_form_rejects_short_name(client, session):
    r = await client.post("/order", data={"name": "Е", "phone": "+79126336319"})
    assert r.status_code == 400 and "как вас зовут" in r.text
    assert await session.scalar(select(Lead)) is None


async def test_form_honeypot_is_silently_dropped(client, session):
    """Скрытое поле заполняют только боты: показываем успех, заявку не сохраняем."""
    r = await client.post("/order", data={"name": "Спам", "phone": "+79126336319", "website": "http://spam"})
    assert r.status_code == 200 and "Заявка отправлена" in r.text
    assert await session.scalar(select(Lead)) is None


async def test_second_form_with_same_phone_is_not_duplicated(client, session):
    data = {"name": "Евгений", "phone": "+7 912 633-63-19", "comment": ""}
    await client.post("/order", data=data)
    await client.post("/order", data=data)
    rows = list(await session.scalars(select(Lead)))
    assert len(rows) == 1


async def test_same_phone_in_other_format_is_not_duplicated(client, session):
    """Один номер, записанный по-разному («+7…», «8…», только цифры), — одна заявка."""
    for phone in ("+7 912 633-63-19", "8 912 633-63-19", "89126336319"):
        await client.post("/order", data={"name": "Евгений", "phone": phone})
    rows = list(await session.scalars(select(Lead)))
    assert len(rows) == 1
    assert rows[0].phone == "+7 912 633-63-19"  # номер сохраняется как ввёл клиент


async def test_notify_failure_does_not_lose_lead(client, session, monkeypatch):
    async def failing_notify(settings, lead):
        return False, "BOT_TOKEN не задан"

    monkeypatch.setattr(leads, "notify", failing_notify)
    r = await client.post("/order", data={"name": "Евгений", "phone": "+79126336319"})
    assert r.status_code == 200 and "Заявка отправлена" in r.text
    lead = await session.scalar(select(Lead))
    assert lead is not None and lead.notified is False and lead.notify_error == "BOT_TOKEN не задан"


async def test_bot_order_flow(env, session_factory, monkeypatch):
    async def fake_notify(settings, lead):
        return True, None

    monkeypatch.setattr(leads, "notify", fake_notify)
    _, feed, rec, _ = env

    await feed(tg.message(text="/order"))
    await feed(tg.message(text="Евгений"))
    await feed(tg.message(text="+7 912 633-63-19"))
    await feed(tg.message(text="парная 2×2,5 м, стены из бревна"))
    assert "Отправляю мастеру?" in rec.texts()[-1]

    await feed(tg.callback("lead:send"))
    async with session_factory() as s:
        lead = await s.scalar(select(Lead))
    assert lead.source == "bot" and lead.tg_id == 555 and lead.name == "Евгений"
    assert any("Заявка отправлена" in t for t in rec.texts())


async def test_bot_order_validates_phone(env, monkeypatch):
    async def fake_notify(settings, lead):
        return True, None

    monkeypatch.setattr(leads, "notify", fake_notify)
    _, feed, rec, _ = env
    await feed(tg.message(text="/order"))
    await feed(tg.message(text="Евгений"))
    await feed(tg.message(text="42"))
    assert any("меньше 10 цифр" in t for t in rec.texts())


async def test_bot_order_comment_can_be_skipped(env, session_factory, monkeypatch):
    async def fake_notify(settings, lead):
        return True, None

    monkeypatch.setattr(leads, "notify", fake_notify)
    _, feed, rec, _ = env
    await feed(tg.message(text="/order"))
    await feed(tg.message(text="Евгений"))
    await feed(tg.message(text="89126336319"))
    await feed(tg.callback("lead:skip"))
    await feed(tg.callback("lead:send"))
    async with session_factory() as s:
        lead = await s.scalar(select(Lead))
    assert lead is not None and lead.comment is None


async def test_start_order_deeplink_asks_name(env):
    _, feed, rec, _ = env
    await feed(tg.message(text="/start order"))
    assert any("Как вас зовут" in t for t in rec.texts())
