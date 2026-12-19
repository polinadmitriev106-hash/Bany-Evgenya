"""Как бот достаёт Telegram: напрямую или через прокси.

aiogram работает на aiohttp, а тот системный прокси не подхватывает — поэтому маршрут выбираем
сами и проверяем делом: сначала напрямую, потом через прокси из `.env` или окружения. Пока бот
работает, маршрут сторожит `watch`: если связь пропала, бот перезапускается и пробует другой путь.

Зачем: 28.11.2026 бот три часа висел живой и молча стучался в умерший прокси, а прямой путь в это
время мог работать. Маршрут больше не задаётся один раз на старте — он проверяется.
"""

import asyncio

import aiohttp

TELEGRAM_URL = "https://api.telegram.org/"
PROBE_TIMEOUT = 10.0
PROBE_ATTEMPTS = 2


async def reachable(proxy: str | None, timeout: float = PROBE_TIMEOUT,
                    attempts: int = PROBE_ATTEMPTS) -> bool:
    """Отвечает ли api.telegram.org этим маршрутом. Любой HTTP-ответ значит связь есть.

    Пробуем дважды: на телефоне-точке доступа и после включения VPN первый TLS-хендшейк
    бывает медленным, и единственная короткая попытка давала ложное «связи нет».
    """
    for _ in range(max(1, attempts)):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
                async with session.get(TELEGRAM_URL, proxy=proxy) as resp:
                    if resp.status < 500:
                        return True
        except Exception:  # noqa: BLE001 — любая сетевая ошибка значит одно: этим путём не пройти
            continue
    return False


async def pick_route(proxy: str, *, probe=reachable) -> tuple[str | None, str]:
    """Выбирает маршрут. Возвращает (прокси или None для прямого пути, описание для лога)."""
    if await probe(None):
        return None, "напрямую, прокси не нужен"
    if proxy and await probe(proxy):
        return proxy, f"через прокси {proxy}"
    # Ни один путь не отвечает. Выбираем прямой, а не прокси: мёртвый прокси — это гарантированный
    # отказ, а прямой путь оживает сам, когда включают VPN на телефоне или раздают интернет с него.
    # Пока бот не в сети, его перезапускает сторож и маршрут проверяется заново каждые две минуты.
    if proxy:
        return None, (f"напрямую: ни прокси {proxy}, ни прямой путь сейчас не отвечают — "
                      "проверю ещё раз на следующем перезапуске")
    return None, "напрямую (связи с Telegram сейчас нет — проверю ещё раз позже)"


async def watch(proxy: str | None, *, probe=reachable, every: float = 30.0,
                fails: int = 3) -> bool:
    """Сторожит маршрут. Возвращает True, когда связь пропала `fails` проверок подряд."""
    bad = 0
    while True:
        await asyncio.sleep(every)
        if await probe(proxy):
            bad = 0
            continue
        bad += 1
        if bad >= fails:
            return True