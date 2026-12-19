"""Защита страниц: политика безопасности содержимого, метки на скриптах, noindex."""

import re
from pathlib import Path

import httpx
import pytest

from app.web.main import create_app

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "web" / "templates"


@pytest.fixture
async def client(settings, session_factory):
    app = create_app(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 follow_redirects=True) as c:
        yield c


async def client_for(settings) -> httpx.AsyncClient:
    app = create_app(settings)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def nonce_from(csp: str) -> str:
    return re.search(r"'nonce-([^']+)'", csp).group(1)


async def test_csp_header_on_every_page(client):
    for url in ("/", "/order", "/privacy", "/calculator"):
        csp = (await client.get(url)).headers["content-security-policy"]
        assert "default-src 'self'" in csp
        assert "object-src 'none'" in csp
        assert "base-uri 'none'" in csp
        assert "frame-ancestors 'none'" in csp
        assert "'unsafe-eval'" not in csp  # иначе чужой скрипт всё равно можно выполнить


async def test_inline_scripts_carry_the_same_nonce_as_the_header(client):
    """Метка в заголовке и метки на скриптах страницы должны совпадать: иначе браузер
    не выполнит свои же скрипты — калькулятор, кнопку «наверх», смену статуса заявки."""
    r = await client.get("/")
    nonce = nonce_from(r.headers["content-security-policy"])
    in_html = re.findall(r'<script[^>]* nonce="([^"]+)"', r.text)
    assert in_html, "на странице нет скриптов с меткой"
    assert all(value == nonce for value in in_html)


async def test_nonce_is_new_on_every_request(client):
    """Метка одноразовая: подсмотренная на одной странице не подойдёт к следующей."""
    first = nonce_from((await client.get("/")).headers["content-security-policy"])
    second = nonce_from((await client.get("/")).headers["content-security-policy"])
    assert first != second


async def test_analytics_hosts_allowed_only_when_counter_is_on(settings):
    """Счётчик посещений выключен — и разрешения на его домены в политике нет."""
    settings.GA_MEASUREMENT_ID = ""
    async with await client_for(settings) as first:
        assert "googletagmanager.com" not in (await first.get("/")).headers["content-security-policy"]
    settings.GA_MEASUREMENT_ID = "G-TESTTEST"
    async with await client_for(settings) as second:
        assert "https://www.googletagmanager.com" in (await second.get("/")).headers["content-security-policy"]


async def test_service_pages_ask_search_engines_not_to_index(client, settings):
    settings.ADMIN_TOKEN = "admin-pass-123"
    for url in ("/admin", "/login", "/order/thanks"):
        assert 'name="robots" content="noindex' in (await client.get(url)).text


def test_templates_have_no_inline_event_handlers():
    """onclick="..." политика безопасности запрещает: кнопка молча перестала бы работать.

    Смотрим именно теги, а не строки: про обработчики можно писать в комментариях,
    и это не повод считать страницу сломанной.
    """
    found = []
    for path in sorted(TEMPLATES.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        for tag in re.finditer(r"<[a-zA-Z][^>]*>", text):
            if re.search(r"\son(click|change|submit|input|load|error|focus|blur)\s*=", tag.group(0)):
                line = text[: tag.start()].count("\n") + 1
                found.append(f"{path.name}:{line}")
    assert not found, "встроенные обработчики не выполнятся: " + ", ".join(found)


def test_every_executable_script_has_a_nonce():
    """Каждый исполняемый <script> должен нести метку, иначе он просто не выполнится."""
    missing = []
    for path in sorted(TEMPLATES.glob("*.html")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if not stripped.startswith("<script"):
                continue
            if 'type="application/ld+json"' in stripped or "src=" in stripped:
                continue  # данные для поисковиков и внешние скрипты живут по другим правилам
            if "nonce=" not in stripped:
                missing.append(f"{path.name}:{number}")
    assert not missing, "скрипты без метки: " + ", ".join(missing)
