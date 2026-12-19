"""Маршрут до Telegram: напрямую или через прокси, и сторож маршрута.

Сеть здесь не нужна: проверка подменяется функцией, которая отвечает по сценарию.
"""

import asyncio

import pytest

from app.bot import netprobe


async def test_direct_route_when_it_works():
    async def probe(proxy, timeout=0):
        assert proxy is None  # сначала всегда пробуем напрямую
        return True

    route, why = await netprobe.pick_route("http://127.0.0.1:10809", probe=probe)
    assert route is None and "напрямую" in why


async def test_proxy_route_when_direct_closed():
    seen = []

    async def probe(proxy, timeout=0):
        seen.append(proxy)
        return proxy is not None  # напрямую закрыто, через прокси проходит

    route, why = await netprobe.pick_route("http://127.0.0.1:10809", probe=probe)
    assert route == "http://127.0.0.1:10809" and "через прокси" in why
    assert seen == [None, "http://127.0.0.1:10809"]


async def test_direct_chosen_when_nothing_works():
    """Ни прокси, ни прямой путь не отвечают — идём напрямую.

    Мёртвый прокси отказывает гарантированно, а прямой путь оживает сам (включили VPN на
    телефоне, раздали с него интернет); сторож перепроверит маршрут через пару минут.
    """
    async def probe(proxy, timeout=0):
        return False

    route, why = await netprobe.pick_route("http://127.0.0.1:10809", probe=probe)
    assert route is None and "не отвечают" in why


async def test_no_proxy_configured_and_direct_closed():
    async def probe(proxy, timeout=0):
        return False

    route, why = await netprobe.pick_route("", probe=probe)
    assert route is None and "нет" in why


async def test_watch_returns_after_three_failures():
    answers = iter([False, False, True, False, False, False])

    async def probe(proxy, timeout=0):
        return next(answers)

    assert await netprobe.watch(None, probe=probe, every=0, fails=3) is True


async def test_watch_survives_single_failures():
    calls = []

    async def probe(proxy, timeout=0):
        calls.append(1)
        return len(calls) % 2 == 0  # обрыв, связь, обрыв, связь — подряд трёх нет

    task = asyncio.create_task(netprobe.watch(None, probe=probe, every=0, fails=3))
    await asyncio.sleep(0.05)
    assert not task.done()  # одиночные обрывы не считаются
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task