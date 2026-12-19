"""Проверка связи с Telegram так, как это делает бот: через aiohttp.

Нужно, чтобы отличить «токен неверный» от «сеть не пускает». aiogram работает на aiohttp,
а тот, в отличие от httpx и браузера, системный прокси сам не подхватывает — поэтому
проверяем и напрямую, и через прокси.

Запуск из корня проекта:
    python tools/check_telegram.py
"""

import asyncio
import os
import sys

import aiohttp

URL = "https://api.telegram.org"


async def try_get(proxy: str | None, label: str) -> bool:
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
            async with session.get(URL, proxy=proxy) as resp:
                print(f"{label}: HTTP {resp.status}")
                return True
    except Exception as exc:  # noqa: BLE001 — любая сетевая ошибка значит одно и то же
        print(f"{label}: нет связи ({type(exc).__name__})")
        return False


async def main() -> int:
    direct = await try_get(None, "напрямую")
    if direct:
        print("сеть в порядке, прокси не нужен")
        return 0

    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or ""
    if not proxy:
        print("прокси в окружении не задан. Если Telegram закрыт — укажите BOT_PROXY в .env")
        return 1

    print(f"пробую прокси из окружения: {proxy}")
    if await try_get(proxy, "через прокси"):
        print("работает через прокси — бот подхватит его сам (BOT_PROXY или HTTPS_PROXY)")
        return 0

    print("ни напрямую, ни через прокси не выходит. Проверьте, запущен ли VPN/прокси.")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))