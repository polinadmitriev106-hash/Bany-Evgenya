"""Сборка статической копии сайта — для выгрузки на Vercel или любой хостинг без Python.

Что делает:
1. Снимает публичные страницы с работающего локального сайта.
2. Скачивает стили, картинки и значок, которые эти страницы подключают.
3. Переписывает абсолютные адреса (canonical, og:url, og:image, карта сайта) на публичный домен.
4. Отключает то, что без сервера работать не может, и честно об этом пишет на странице:
   онлайн-заявка и живой пересчёт калькулятора. Цены и текст при этом остаются настоящими —
   страницы снимаются с работающего приложения, где они собраны из прайса.

Запуск (сайт должен быть поднят локально, бот не нужен):

    python tools/make_static_site.py --base http://127.0.0.1:8010 \
        --out site --site-url https://bany-evgenya.vercel.app
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# Страницы, которые попадают в статику: путь на сайте -> файл в папке выгрузки.
PAGES = {
    "/": "index.html",
    "/order": "order.html",
    # страница благодарности лежит отдельным файлом: папка order/ спорила бы
    # с файлом order.html за один и тот же адрес /order
    "/order/thanks": "thanks.html",
    "/calculator": "calculator.html",
    "/articles": "articles.html",
    "/gde-rabotaem": "gde-rabotaem.html",
    "/privacy": "privacy.html",
}

TEXT_FILES = {
    "/robots.txt": "robots.txt",
    "/sitemap.xml": "sitemap.xml",
}

ASSET_RE = re.compile(r'(?:href|src|data-src|content)="(/[^"]+)"')
SRCSET_RE = re.compile(r'srcset="([^"]+)"')
CSS_URL_RE = re.compile(r'url\((["\']?)(/[^)"\']+)\1\)')
FORM_RE = re.compile(r'<form\b[^>]*action="/order"[^>]*>.*?</form>', re.S)

LOCAL_HOSTS = re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?")

# Вебхук приёма заявок: публичный адрес туннеля, порт 5679 смотрит в прокси .claude/webhook-proxy.cjs,
# тот пропускает только /webhook/*. Настроен в личном n8n — см. заявки-n8n/README — подключение.md
BOOKING_URL_DEFAULT = "https://hq6h6q6h-5679.euw.devtunnels.ms/webhook/banya-booking"
LOCAL_HOSTS_ABS_RE = re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?(/static/[^\"'\s)]+)")

FORM_NOTE = (
    '<p class="form-note" style="margin-top:18px">'
    "Заявка уходит мастеру в Telegram сразу, как вы нажмёте кнопку. "
    'Если что-то пойдёт не так — позвоните: <a href="tel:{phone}">{phone_pretty}</a>.'
    "</p>\n"
)

# Заявка уходит напрямую в n8n: на статике нет своего сервера, поэтому форма
# отправляет имя, телефон и описание обычным POST на вебхук.
OFFLINE_NOTE = (
    '<p class="form-note" style="margin-top:18px">'
    "<strong>Это статическая копия сайта:</strong> онлайн-заявка здесь не отправляется. "
    'Позвоните: <a href="tel:{phone}">{phone_pretty}</a> — и мастер перезвонит в рабочее время.'
    "</p>\n"
)
BOOKING_SCRIPT = """
<script>
  // Заявка с формы: сервера на статике нет, поэтому данные уходят прямо в n8n.
  (function () {
    var BOOKING_URL = "%(booking_url)s";
    var PHONE = "%(phone)s";
    var PHONE_PRETTY = "%(phone_pretty)s";
    var forms = document.querySelectorAll("[data-lead-form], [data-lead-quick]");
    if (!forms.length) return;

    Array.prototype.forEach.call(forms, function (form) {
      var note = document.createElement("p");
      note.className = "form-note";
      note.setAttribute("role", "status");
      note.setAttribute("aria-live", "polite");
      note.hidden = true;
      form.appendChild(note);

      function say(text) { note.hidden = false; note.textContent = text; }

      function sayCall(text) {
        note.hidden = false;
        note.textContent = text + " Позвоните: ";
        var a = document.createElement("a");
        a.href = "tel:" + PHONE;
        a.textContent = PHONE_PRETTY;
        note.appendChild(a);
        note.appendChild(document.createTextNode("."));
      }

      form.addEventListener("submit", function (event) {
        event.preventDefault();
        var data = new FormData(form);
        var payload = {
          name: (data.get("name") || "").trim(),
          phone: (data.get("phone") || "").trim(),
          comment: (data.get("comment") || "").trim(),
          website: (data.get("website") || "").trim(),
          source: "bany-evgenya.vercel.app"
        };
        var button = form.querySelector("[data-lead-submit], button[type=submit]");
        var label = button ? button.textContent : "";
        if (button) { button.disabled = true; button.textContent = "Отправляю…"; }
        say("Отправляю заявку…");

        fetch(BOOKING_URL, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        })
          .then(function (response) { return response.json(); })
          .then(function (result) {
            if (result && result.ok) { window.location.href = "/thanks"; return; }
            sayCall((result && result.error) ? result.error : "Заявка не ушла.");
            if (button) { button.disabled = false; button.textContent = label; }
          })
          .catch(function () {
            sayCall("Заявка не ушла: мастеру сейчас не дозвониться из сети.");
            if (button) { button.disabled = false; button.textContent = label; }
          });
      });
    });
  })();
</script>
"""

CALC_NOTE = (
    '<p class="form-note" style="margin-top:14px">'
    "<strong>Это статическая копия сайта:</strong> живой пересчёт работает только на сервере. "
    "Здесь показан пример расчёта; точную смету мастер составит после замера."
    "</p>\n"
)

SECURITY_HEADERS = [
    {"key": "X-Content-Type-Options", "value": "nosniff"},
    {"key": "X-Frame-Options", "value": "SAMEORIGIN"},
    {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
]


def phone_href(phone: str) -> str:
    """Номер для ссылки tel: — только цифры и ведущий плюс."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    return f"+{digits}" if digits else phone


def phone_from_site(base: str) -> tuple[str, str]:
    """Телефон берём с самого сайта, а не пишем в сборщике: он приходит из настроек."""
    html = fetch(base, "/").decode("utf-8")
    match = re.search(r'href="tel:(\+?\d+)"', html)
    if not match:
        return "", ""
    digits = "".join(ch for ch in match.group(1) if ch.isdigit())
    if len(digits) == 11 and digits[0] in "78":
        pretty = f"+{digits[0]} ({digits[1:4]}) {digits[4:7]}-{digits[7:9]}-{digits[9:11]}"
    else:
        pretty = match.group(1)
    return f"+{digits}", pretty


def fetch(base: str, path: str) -> bytes:
    url = urllib.parse.urljoin(base, path)
    with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310
        return resp.read()


def article_slugs(base: str) -> list[str]:
    html = fetch(base, "/articles").decode("utf-8")
    return sorted(set(re.findall(r'href="/articles/([a-z0-9\-]+)"', html)))


def collect_assets(html: str) -> set[str]:
    """Только ресурсы из /static/: страницы в статике лежат файлами, их скачивать не нужно."""
    found: set[str] = set()
    for match in ASSET_RE.finditer(html):
        url = match.group(1)
        if url.startswith("/static/"):
            found.add(url)
    for match in SRCSET_RE.finditer(html):
        for part in match.group(1).split(","):
            url = part.strip().split(" ")[0]
            if url.startswith("/static/"):
                found.add(url)
    # og:image и прочее прописаны полным адресом с localhost — их тоже забираем
    for match in LOCAL_HOSTS_ABS_RE.finditer(html):
        found.add(match.group(1))
    return found


def rewrite_html(html: str, site_url: str, phone_pretty: str, phone: str,
                 booking_url: str) -> str:
    """Приводим страницу к жизни без сервера."""
    # 1. Абсолютные адреса — на публичный домен (сейчас там localhost).
    html = LOCAL_HOSTS.sub(site_url, html)

    # 2. nonce у скриптов нужен только вместе с заголовком CSP, на статике его нет.
    html = re.sub(r'\s+nonce="[^"]*"', "", html)

    # 3. Заявки: своего сервера на статике нет, поэтому форму переводим на вебхук n8n.
    #    Форм на сайте две — на главной и на странице заявки, правим обе.
    if 'action="/order"' in html:
        note = (FORM_NOTE if booking_url else OFFLINE_NOTE).format(
            phone=phone_href(phone), phone_pretty=phone_pretty)

        def redecorate(match: re.Match) -> str:
            block = match.group(0).replace('action="/order"', 'action="#"')
            if not booking_url:
                # вебхука нет — кнопка не должна делать вид, что отправляет
                block = re.sub(
                    r"(<button\b[^>]*?)\btype=\"submit\"",
                    r'\1type="button" disabled aria-disabled="true"', block, count=1,
                )
            return block.replace("</form>", note + "</form>", 1)

        html = FORM_RE.sub(redecorate, html)
        if booking_url:
            script = BOOKING_SCRIPT % {
                "booking_url": booking_url,
                "phone": phone_href(phone),
                "phone_pretty": phone_pretty,
            }
            html = html.replace("</body>", script + "</body>", 1)

    # 4. Калькулятор: живой пересчёт ходит на сервер — убираем только этот кусок кода.
    #    Целиком <script> удалять нельзя: на главной в том же блоке лежит просмотр фото.
    for comment, trigger in (("Мини-калькулятор", "/calculator/estimate"),
                             ("Пересчитываем", "data-calc")):
        if trigger not in html:
            continue
        html = re.sub(
            r"\n?[ \t]*//[^\n]*" + re.escape(comment) + r"[\s\S]*?\}\)\(\);",
            "",
            html,
            count=1,
        )

    if "data-calc" in html or "data-estimate" in html:
        # записку ставим внутрь блока с цифрами: там её и ждут
        html = re.sub(
            r'(<[a-z]+ class="(?:calc-result|estimate__out)[^"]*"[^>]*>)',
            r"\1\n" + CALC_NOTE,
            html,
            count=1,
        )

    return html


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать статическую копию сайта")
    parser.add_argument("--base", default="http://127.0.0.1:8010", help="адрес работающего сайта")
    parser.add_argument("--out", default="site", help="папка для статики")
    parser.add_argument("--site-url", required=True, help="публичный адрес сайта")
    parser.add_argument("--booking-url", default=BOOKING_URL_DEFAULT,
                        help="вебхук n8n для заявок; пусто — форма будет отключена")
    args = parser.parse_args()

    base = args.base.rstrip("/")
    site_url = args.site_url.rstrip("/")
    booking_url = args.booking_url.strip()
    out = Path(args.out)
    phone, phone_pretty = phone_from_site(base)
    if not phone:
        print("Не нашёл телефон на сайте — ссылка в записке будет пустой", file=sys.stderr)

    pages = dict(PAGES)
    for slug in article_slugs(base):
        pages[f"/articles/{slug}"] = f"articles/{slug}.html"

    assets: set[str] = set()
    written = 0

    for path, filename in pages.items():
        try:
            raw = fetch(base, path).decode("utf-8")
        except urllib.error.HTTPError as exc:
            print(f"  страница {path}: {exc.code}, пропускаю")
            continue
        assets |= collect_assets(raw)
        html = rewrite_html(raw, site_url, phone_pretty, phone, booking_url)
        target = out / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
        written += 1
        print(f"  {path} -> {filename}")

    for path, filename in TEXT_FILES.items():
        try:
            text = fetch(base, path).decode("utf-8")
        except urllib.error.HTTPError:
            continue
        text = LOCAL_HOSTS.sub(site_url, text)
        target = out / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        written += 1
        print(f"  {path} -> {filename}")

    # Картинки из стилей: их в разметке страницы не видно.
    for name in ("style.css", "banya.css"):
        try:
            css = fetch(base, f"/static/{name}")
        except urllib.error.HTTPError:
            continue
        for match in CSS_URL_RE.finditer(css.decode("utf-8")):
            assets.add(match.group(2))

    skipped = 0
    for asset in sorted(assets):
        if asset.startswith("//") or asset in ("/",):
            continue
        try:
            data = fetch(base, asset)
        except urllib.error.HTTPError as exc:
            print(f"  ресурс {asset}: {exc.code}, пропускаю")
            skipped += 1
            continue
        target = out / asset.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    vercel = out / "vercel.json"
    vercel.write_text(
        '{\n  "$schema": "https://openapi.vercel.sh/vercel.json",\n'
        '  "cleanUrls": true,\n  "trailingSlash": false,\n'
        '  "rewrites": [\n'
        '    { "source": "/order/thanks", "destination": "/thanks" }\n'
        "  ],\n"
        '  "headers": [\n    {\n      "source": "/(.*)",\n      "headers": [\n'
        + ",\n".join(f'        {{ "key": "{h["key"]}", "value": "{h["value"]}" }}' for h in SECURITY_HEADERS)
        + "\n      ]\n    }\n  ]\n}\n",
        encoding="utf-8",
    )

    print(f"\nСобрано страниц и файлов: {written}")
    print(f"Ресурсов скачано: {len(assets) - skipped}, пропущено: {skipped}")
    print(f"Папка: {out.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
