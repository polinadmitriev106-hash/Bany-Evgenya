"""Публичные страницы: лендинг, заявка, спасибо, политика, robots и sitemap, проверка здоровья."""

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import leads as leads_service
from app.video.ffmpeg import ffmpeg_available
from app.web import articles, calculator, content
from app.web.deps import get_session, get_settings, rate_ok, render

router = APIRouter()

EMPTY_FORM = {"name": "", "phone": "", "comment": ""}

# Страницы для карты сайта: путь и приоритет. Статьи добавляются отдельно — их список в articles.py
SITEMAP_PAGES = [("/", "1.0"), ("/order", "0.9"), ("/calculator", "0.8"),
                 ("/articles", "0.6"), ("/gde-rabotaem", "0.6"), ("/privacy", "0.3")]


def sitemap_pages() -> list[tuple[str, str]]:
    """Карта сайта: постоянные страницы плюс каждая статья."""
    return SITEMAP_PAGES + [(f"/articles/{item['slug']}", "0.6") for item in articles.ARTICLES]


def landing_context() -> dict:
    """Всё изменяемое содержимое лендинга — из app/web/content.py."""
    return {"works": content.WORKS, "cases": content.CASES, "faq": content.FAQ,
            "reviews": content.REVIEWS, "team": content.TEAM,
            "services": content.SERVICES, "advantages": content.ADVANTAGES,
            "advantage_photo": content.ADVANTAGE_PHOTO, "featured_works": content.FEATURED_WORKS}


@router.get("/")
async def index(request: Request):
    return render(request, "index.html", **landing_context())


@router.get("/order")
async def order_page(request: Request):
    crumbs = content.crumbs(("Заявка на замер", "/order"))
    return render(request, "order.html", form=EMPTY_FORM, error=None, crumbs_list=crumbs)


@router.post("/order")
async def order_submit(request: Request, name: str = Form(""), phone: str = Form(""),
                       comment: str = Form(""), website: str = Form(""),
                       session: AsyncSession = Depends(get_session)):
    crumbs = content.crumbs(("Заявка на замер", "/order"))
    form = {"name": leads_service.clean(name, leads_service.MAX_NAME),
            "phone": leads_service.clean(phone, leads_service.MAX_PHONE),
            "comment": leads_service.clean(comment, leads_service.MAX_COMMENT)}

    # honeypot: скрытое поле заполняют только боты. Ведём себя так же, как с настоящей заявкой.
    if website.strip():
        return RedirectResponse("/order/thanks", status_code=303)

    # Частые отправки — это скрипт: каждая заявка уходит мастеру в Telegram, поэтому спам
    # выключаем счётчиком. Пять заявок за десять минут живому человеку хватит с запасом.
    if not rate_ok(request, "rate_order"):
        return render(request, "order.html", form=form, crumbs_list=crumbs, status_code=429,
                      error="Слишком много заявок с вашего адреса. Позвоните нам — так быстрее.")

    data, error = leads_service.validate(name, phone, comment)
    if data is None:
        return render(request, "order.html", form=form, error=error, crumbs_list=crumbs, status_code=400)

    lead, _ = await leads_service.create(session, get_settings(request), **data)
    # номер показываем на странице спасибо; передаём через query, чтобы не хранить в сессии
    return RedirectResponse(f"/order/thanks?phone={lead.phone}", status_code=303)


@router.get("/order/thanks")
async def order_thanks(request: Request, phone: str = ""):
    crumbs = content.crumbs(("Заявка на замер", "/order"), ("Готово", None))
    return render(request, "thanks.html", crumbs_list=crumbs, phone=phone[:25])


@router.get("/calculator")
async def calculator_page(request: Request):
    """Калькулятор: считает по прайсу из базы знаний, каждая строка — с номером позиции."""
    form = calculator.parse_form(request.query_params)
    crumbs = content.crumbs(("Калькулятор стоимости", "/calculator"))
    return render(request, "calculator.html", form=form, result=calculator.compute(form),
                  groups=calculator.work_groups(form), rooms=calculator.ROOMS,
                  share=calculator.as_query(form), crumbs_list=crumbs)


@router.get("/calculator/estimate")
async def calculator_estimate(request: Request):
    """Быстрый расчёт для блока на главной: только размеры парной и площадь полков.

    Считает тот же `calculator.compute`, что и полный калькулятор, — цифры не расходятся.
    Остальные работы берутся из набора по умолчанию.
    """
    params = request.query_params
    form = calculator.parse_form({
        "p_len": params.get("p_len", ""), "p_wid": params.get("p_wid", ""),
        "p_hgt": params.get("p_hgt", ""), "shelves": params.get("shelves", ""),
    })
    result = calculator.compute(form)
    return JSONResponse({"total": result["total"], "lines": len(result["lines"])})


@router.get("/articles")
async def articles_page(request: Request):
    """Статьи: разборы по регламенту, прайсу и договору. Список — в app/web/articles.py."""
    crumbs = content.crumbs(("Статьи", "/articles"))
    return render(request, "articles.html", articles=articles.ARTICLES, crumbs_list=crumbs)


@router.get("/articles/{slug}")
async def article_page(request: Request, slug: str):
    """Одна статья. Ссылки на другие статьи — только те, что существуют."""
    found = articles.by_slug(slug)
    if found is None:
        raise HTTPException(status_code=404)
    crumbs = content.crumbs(("Статьи", "/articles"), (found["nav_title"], None))
    return render(request, "article.html", article=found, related=articles.related(found),
                  crumbs_list=crumbs)


@router.get("/gde-rabotaem")
async def area_page(request: Request):
    """География работ: только то, что записано в регламенте — зона, замер, выезд, зимние условия."""
    crumbs = content.crumbs(("Где работаем", "/gde-rabotaem"))
    return render(request, "article.html", article=articles.AREA,
                  related=articles.related(articles.AREA), crumbs_list=crumbs)


@router.get("/privacy")
async def privacy(request: Request):
    crumbs = content.crumbs(("Политика конфиденциальности", "/privacy"))
    return render(request, "privacy.html", crumbs_list=crumbs)


@router.get("/robots.txt", response_class=PlainTextResponse)
async def robots(request: Request):
    settings = get_settings(request)
    lines = [
        "User-agent: *",
        "Allow: /",
        # служебные страницы поисковикам не нужны
        "Disallow: /admin",
        "Disallow: /login",
        "Disallow: /cabinet",
        "Disallow: /media/",
        "Disallow: /demo",
        "Disallow: /order/thanks",
        "",
        f"Sitemap: {settings.site_url}/sitemap.xml",
    ]
    return PlainTextResponse("\n".join(lines) + "\n")


@router.get("/sitemap.xml")
async def sitemap(request: Request):
    settings = get_settings(request)
    base = settings.site_url
    urls = "".join(
        f"<url><loc>{base}{path}</loc><priority>{priority}</priority></url>"
        for path, priority in sitemap_pages()
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + urls + "</urlset>"
    )
    return Response(xml, media_type="application/xml")


@router.get("/healthz")
async def healthz(request: Request, session: AsyncSession = Depends(get_session)):
    """Проверка для мониторинга: база отвечает и ffmpeg установлен."""
    try:
        await session.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    ffmpeg_ok = ffmpeg_available(get_settings(request).FFMPEG_PATH)
    body = {"status": "ok" if db_ok and ffmpeg_ok else "degraded", "db": db_ok, "ffmpeg": ffmpeg_ok}
    return JSONResponse(body, status_code=200 if db_ok else 503)