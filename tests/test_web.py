import re
from datetime import timedelta

import httpx
import pytest

from app.models import Aspect, JobStatus, LoginToken, Template
from app.services import auth, jobs, users
from app.timeutil import utcnow
from app.web import routes
from app.web.main import create_app


@pytest.fixture
async def client(settings, session_factory):
    routes.admin.attempts.clear()
    app = create_app(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 follow_redirects=True) as c:
        yield c


async def test_public_pages(client):
    r = await client.get("/")
    text = re.sub(r"<[^>]+>", "", r.text).replace("&nbsp;", " ")
    assert r.status_code == 200
    # лендинг по внутренней отделке бань: заголовок, этапы, телефон и галерея работ
    assert "Внутренняя отделка бань и парных" in text
    assert "Этапы — под вашу баню" in text
    assert "Четыре этапа" not in text          # число этапов индивидуально
    assert "+7 (912) 633-63-19" in text and 'href="tel:+79126336319"' in r.text
    assert r.text.count('class="gal"') == 1 and r.text.count("/static/works/work-") >= 18
    assert (await client.get("/privacy")).status_code == 200
    assert (await client.get("/order")).status_code == 200
    health = await client.get("/healthz")
    assert health.status_code == 200 and health.json()["db"] is True


async def test_landing_checklist_blocks(client):
    """Пункты чек-листа, которые видны на главной: кейсы, 5 вопросов, кнопка заявки на первом экране."""
    html = (await client.get("/")).text
    assert 'id="cases"' in html and html.count('class="case"') == 3
    assert 'id="faq"' in html and html.count('class="faq__item"') == 5
    # кнопка «Рассчитать стоимость» и заявка в первом экране
    hero = html.split('class="hero"', 1)[1].split('id="services"', 1)[0]
    assert 'href="/calculator"' in hero and "Рассчитать стоимость" in hero
    assert "Оставить заявку" in html and 'id="order"' in html
    # кнопка заявки на телефоне
    assert 'class="mobile-cta"' in html and 'mobile-cta__btn' in html


async def test_seo_markup(client, settings):
    html = (await client.get("/")).text
    assert "<title>" in html and "внутренняя отделка бань" in html
    assert '<meta name="description" content="' in html
    assert '<link rel="canonical"' in html
    assert 'property="og:title"' in html and 'property="og:image"' in html
    assert 'application/ld+json' in html and '"HomeAndConstructionBusiness"' in html
    assert '"FAQPage"' in html
    assert "/static/og.jpg" in html


async def test_robots_and_sitemap(client):
    r = await client.get("/robots.txt")
    assert r.status_code == 200 and "text/plain" in r.headers["content-type"]
    assert "Disallow: /admin" in r.text and "Sitemap:" in r.text
    s = await client.get("/sitemap.xml")
    assert s.status_code == 200 and "<urlset" in s.text and "<loc>" in s.text


async def test_404_page(client):
    r = await client.get("/net-takoy-stranicy", headers={"accept": "text/html"})
    assert r.status_code == 404
    assert "Такой страницы нет" in r.text and 'href="/order"' in r.text
    # для файлов и API остаётся JSON, а не HTML
    j = await client.get("/net-takoy-stranicy", headers={"accept": "application/json"})
    assert j.status_code == 404 and "text/html" not in j.headers.get("content-type", "")


async def test_login_flow(client, session, user):
    token = await auth.create_login_token(session, user.id)
    r = await client.get(f"/login?token={token}")
    assert r.status_code == 200 and "Войти" in r.text
    r = await client.get(f"/login?token={token}")  # GET не гасит токен
    assert 'name="token"' in r.text
    r = await client.post("/login", data={"token": token}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/cabinet"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    assert (await client.get("/cabinet")).status_code == 200
    r = await client.post("/login", data={"token": token}, follow_redirects=False)
    assert r.status_code == 403  # повторно нельзя


async def test_expired_token(client, session, user):
    token = await auth.create_login_token(session, user.id)
    row = await session.get(LoginToken, auth.hash_token(token))
    row.expires_at = utcnow() - timedelta(minutes=1)
    await session.commit()
    assert (await client.post("/login", data={"token": token})).status_code == 403


async def test_cabinet_requires_session(client):
    r = await client.get("/cabinet", follow_redirects=False)
    assert r.status_code == 303


async def test_media_only_for_owner(client, session, user, settings):
    job = await jobs.create_job(session, user, jobs.NewJob(Template.simple, Aspect.square, "demo", ["f"]), settings)
    path = settings.jobs_dir / job.uuid / "result.mp4"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"mp4")
    job.result_path, job.status = str(path), JobStatus.done
    await session.commit()
    stranger, _ = await users.get_or_create(session, 999, None, None, settings)
    token = await auth.create_login_token(session, stranger.id)
    await client.post("/login", data={"token": token})
    assert (await client.get(f"/media/{job.uuid}.mp4")).status_code == 404
    client.cookies.clear()
    token = await auth.create_login_token(session, user.id)
    await client.post("/login", data={"token": token})
    r = await client.get(f"/media/{job.uuid}.mp4")
    assert r.status_code == 200 and r.content == b"mp4"
    assert job.uuid in (await client.get("/cabinet/jobs")).text


async def test_cabinet_polls_only_while_jobs_in_progress(client, session, user, settings):
    job = await jobs.create_job(session, user, jobs.NewJob(Template.simple, Aspect.square, "demo", ["f"]), settings)
    token = await auth.create_login_token(session, user.id)
    await client.post("/login", data={"token": token})
    # задача в очереди: фрагмент опрашивается раз в 5 сек
    assert 'hx-trigger="every 5s"' in (await client.get("/cabinet")).text
    path = settings.jobs_dir / job.uuid / "result.mp4"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"mp4")
    job.result_path, job.status = str(path), JobStatus.done
    await session.commit()
    # всё готово: опроса нет, плеер с id и hx-preserve, чтобы обновление его не сбрасывало
    for url in ("/cabinet", "/cabinet/jobs"):
        html = (await client.get(url)).text
        assert "hx-trigger" not in html
        assert f'id="video-{job.uuid}" hx-preserve' in html


async def test_admin_disabled_without_token(client):
    assert (await client.get("/admin")).status_code == 404
    assert (await client.post("/admin/login", data={"token": ""})).status_code == 404


async def test_admin_login(client, settings):
    settings.ADMIN_TOKEN = "admin-pass-123"
    assert (await client.post("/admin/login", data={"token": "wrong"})).status_code == 401
    r = await client.post("/admin/login", data={"token": "admin-pass-123"})
    assert r.status_code == 200 and "Последние 50 задач" in r.text


async def test_admin_bruteforce_block(client, settings):
    settings.ADMIN_TOKEN = "admin-pass-123"
    for _ in range(5):
        await client.post("/admin/login", data={"token": "nope"})
    r = await client.post("/admin/login", data={"token": "admin-pass-123"})
    assert r.status_code == 429


async def test_security_headers_on_pages(client):
    """Заголовки нужны на любой странице, а не только на главной."""
    for url in ("/", "/order", "/privacy"):
        r = await client.get(url)
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    # сайт пока на http: HSTS браузер всё равно проигнорирует, поэтому не шлём
    assert "strict-transport-security" not in (await client.get("/")).headers


async def test_hsts_appears_on_https(settings):
    """После публикации на https браузер должен запомнить, что сайт только по https."""
    settings.BASE_URL = "https://banya.example"
    app = create_app(settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://testserver") as c:
        r = await c.get("/")
    assert r.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
