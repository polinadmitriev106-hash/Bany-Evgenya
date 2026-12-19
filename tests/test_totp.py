"""Второй фактор админки: код из приложения-аутентификатора вдобавок к токену."""

import httpx
import pytest

from app.services import totp
from app.web.main import create_app

# Вектор из RFC 6238 (приложение B): секрет «12345678901234567890», счётчик 1 (T=59 с).
# Проверяем свой расчёт по стандарту, а не только сам с собой.
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
RFC_TIME = 59.0


@pytest.fixture(autouse=True)
def clean_used_codes():
    totp.clear_used()
    yield
    totp.clear_used()


@pytest.fixture
async def client(settings, session_factory):
    app = create_app(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 follow_redirects=True) as c:
        yield c


def test_code_matches_the_standard():
    assert totp.code_now(RFC_SECRET, now=RFC_TIME) == "287082"


def test_right_code_passes_and_wrong_code_does_not():
    code = totp.code_now(RFC_SECRET, now=RFC_TIME)
    assert totp.verify(RFC_SECRET, code, now=RFC_TIME) is True
    assert totp.verify(RFC_SECRET, "000000", now=RFC_TIME) is False
    assert totp.verify(RFC_SECRET, "", now=RFC_TIME) is False
    assert totp.verify(RFC_SECRET, "28708", now=RFC_TIME) is False  # короче шести цифр


def test_neighbour_step_is_accepted():
    """Часы на телефоне могут отставать на несколько секунд — соседний шаг принимаем."""
    code = totp.code_now(RFC_SECRET, now=RFC_TIME + totp.STEP)
    assert totp.verify(RFC_SECRET, code, now=RFC_TIME) is True


def test_old_code_is_not_accepted():
    """Код из прошлого окна не годится: иначе он остаётся ключом навсегда."""
    base = 1_700_000_000.0  # обычное время: вектор из RFC берём там, где нужен именно он
    old = totp.code_now(RFC_SECRET, now=base - 5 * totp.STEP)
    assert old != totp.code_now(RFC_SECRET, now=base)
    assert totp.verify(RFC_SECRET, old, now=base) is False


def test_same_code_does_not_work_twice():
    """Подсмотренный код нельзя повторить в те же 30 секунд: вход уже был."""
    code = totp.code_now(RFC_SECRET, now=RFC_TIME)
    assert totp.verify(RFC_SECRET, code, now=RFC_TIME) is True
    assert totp.verify(RFC_SECRET, code, now=RFC_TIME) is False


def test_secret_from_env_forgives_case_and_spaces():
    code = totp.code_now(RFC_SECRET, now=RFC_TIME)
    messy = " " + RFC_SECRET.lower()[:4] + " " + RFC_SECRET.lower()[4:] + " "
    assert totp.verify(messy, code, now=RFC_TIME) is True


def test_new_secret_is_long_enough_and_unique():
    first, second = totp.new_secret(), totp.new_secret()
    assert first != second and len(first) >= 32  # 160 бит в base32


async def test_login_without_code_when_second_factor_is_off(client, settings):
    settings.ADMIN_TOKEN = "admin-pass-123"
    settings.ADMIN_TOTP_SECRET = ""
    r = await client.post("/admin/login", data={"token": "admin-pass-123"})
    assert r.status_code == 200 and "Последние 50 задач" in r.text


async def test_login_page_asks_for_code_only_when_enabled(client, settings):
    settings.ADMIN_TOKEN = "admin-pass-123"
    settings.ADMIN_TOTP_SECRET = ""
    assert 'name="code"' not in (await client.get("/admin")).text
    settings.ADMIN_TOTP_SECRET = RFC_SECRET
    assert 'name="code"' in (await client.get("/admin")).text


async def test_login_needs_code_when_enabled(client, settings):
    """Одного токена мало: без кода в админку не пускаем."""
    settings.ADMIN_TOKEN = "admin-pass-123"
    settings.ADMIN_TOTP_SECRET = RFC_SECRET
    r = await client.post("/admin/login", data={"token": "admin-pass-123"})
    assert r.status_code == 401 and "Неверный токен или код" in r.text

    code = totp.code_now(RFC_SECRET)
    r = await client.post("/admin/login", data={"token": "admin-pass-123", "code": code})
    assert r.status_code == 200 and "Последние 50 задач" in r.text


async def test_wrong_code_counts_as_a_failed_attempt(client, settings):
    """Подбор кода должен так же упираться в блокировку, как подбор токена."""
    settings.ADMIN_TOKEN = "admin-pass-123"
    settings.ADMIN_TOTP_SECRET = RFC_SECRET
    for _ in range(5):
        r = await client.post("/admin/login", data={"token": "admin-pass-123", "code": "000000"})
        assert r.status_code == 401
    r = await client.post("/admin/login", data={"token": "admin-pass-123",
                                                "code": totp.code_now(RFC_SECRET)})
    assert r.status_code == 429
