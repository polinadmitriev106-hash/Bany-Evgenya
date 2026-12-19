"""Точка входа: `python -m app` поднимает бота, воркер очереди и сайт в одном процессе."""

import asyncio
import contextlib
import logging
import secrets
import sys
import time

from app import db
from app.config import Settings, get_settings
from app.llm.registry import get_llm
from app.services import backup, cleanup
from app.services.worker import safe_error
from app.video.ffmpeg import ffmpeg_available
from app.video.registry import get_video_provider

log = logging.getLogger("app")
DAY = 24 * 3600

# Что делать после остановки бота.
BOT_STOPPED = "stopped"   # остановлен штатно, повторять не нужно
BOT_RETRY = "retry"       # сорвалась сеть, прокси или сам Telegram — пробуем снова
BOT_FATAL = "fatal"       # токен не записан или неверный — повторять бессмысленно

# Пауза перед следующей попыткой, секунды; дальше берётся последнее значение.
BOT_RETRY_DELAYS = (5, 15, 30, 60, 120, 300)
# Если бот проработал дольше этого времени, следующий сбой считаем новым.
BOT_RUN_OK_SEC = 300


def bot_retry_delay(attempt: int) -> int:
    """Пауза перед попыткой номер attempt (0 — первая после сбоя)."""
    return BOT_RETRY_DELAYS[min(attempt, len(BOT_RETRY_DELAYS) - 1)]


def setup_logging(level: str) -> None:
    logging.basicConfig(level=level.upper(), stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx пишет в лог полные URL, а в URL Telegram есть токен бота: приглушаем
    for noisy in ("httpx", "httpcore", "aiogram.event"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def check_secret_key(settings: Settings) -> None:
    """Без SECRET_KEY веб не стартует. Локально (http) создаём временный ключ с предупреждением."""
    if settings.SECRET_KEY:
        return
    if settings.is_https:
        sys.exit("SECRET_KEY не задан. Сгенерируйте: python -c \"import secrets; print(secrets.token_urlsafe(32))\"")
    settings.SECRET_KEY = secrets.token_urlsafe(32)
    log.warning("SECRET_KEY не задан: создан временный ключ, входы в кабинет сбросятся при перезапуске")


async def daily_cleanup(settings: Settings) -> None:
    while True:
        await asyncio.sleep(DAY)
        try:
            async with db.get_session_factory()() as session:
                await cleanup.cleanup_expired(session, settings)
        except Exception:
            log.exception("Ошибка автоочистки")
        # Копия базы — здесь же: сайт может работать месяцами без перезапуска, и без этой
        # строки копий не появилось бы вовсе. Повторы при перезапусках отсекает сам backup.make
        backup.make(settings)


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    settings.jobs_dir.mkdir(parents=True, exist_ok=True)
    session_factory = db.setup(settings.DATABASE_URL)
    await db.init_db()
    async with session_factory() as session:
        await cleanup.cleanup_expired(session, settings)
    # Копия при каждом запуске: заявки могли прийти, пока приложение было закрыто
    backup.make(settings)
    if not ffmpeg_available(settings.FFMPEG_PATH):
        log.warning("ffmpeg не найден (%s): ролики собираться не будут. Установите ffmpeg", settings.FFMPEG_PATH)
    get_video_provider(settings)  # предупредит, если replicate включён без ключа
    llm = get_llm(settings)
    log.info("Видео: %s, ИИ-тексты: %s", settings.VIDEO_PROVIDER, llm.name)

    background: list[asyncio.Task] = [asyncio.create_task(daily_cleanup(settings))]
    if settings.DEMO_MODE and settings.RUN_WEB:
        from app.services import demo

        background.append(asyncio.create_task(demo.cleanup_loop(settings)))
    run_bot_flag = settings.RUN_BOT and bool(settings.BOT_TOKEN)
    if settings.RUN_BOT and not settings.BOT_TOKEN:
        log.warning("BOT_TOKEN не задан: бот не запущен, работает только сайт. Токен выдаёт @BotFather")
    if not run_bot_flag and not settings.RUN_WEB:
        sys.exit("Нечего запускать: RUN_BOT и RUN_WEB выключены (или не задан BOT_TOKEN)")
    bot_task = None
    if run_bot_flag:
        bot_task = asyncio.create_task(
            run_bot_forever(settings, session_factory, llm, standalone=not settings.RUN_WEB))
    failed = False
    try:
        if settings.RUN_WEB:
            # сайт главный: ошибки бота логируются внутри run_bot, сайт работает дальше
            check_secret_key(settings)
            await serve_web(settings)
        elif bot_task is not None:
            failed = not await bot_task
    finally:
        for task in [*background, bot_task]:
            if task is not None:
                task.cancel()
        await asyncio.gather(*[t for t in [*background, bot_task] if t is not None], return_exceptions=True)
        await db.dispose()
    if failed:
        sys.exit(1)


async def serve_web(settings: Settings) -> None:
    import uvicorn

    from app.web.main import create_app

    config = uvicorn.Config(create_app(settings), host=settings.WEB_HOST, port=settings.WEB_PORT,
                            log_level="warning")
    log.info("Сайт: http://localhost:%s (публичный адрес: %s)", settings.WEB_PORT, settings.BASE_URL)
    await uvicorn.Server(config).serve()


async def run_bot(settings: Settings, session_factory, llm, standalone: bool = False) -> str:
    """Запускает бота и воркер очереди. Сайт не роняет: любую ошибку логирует понятным текстом
    и возвращает статус — BOT_STOPPED, BOT_RETRY или BOT_FATAL (см. константы выше)."""
    from aiogram.exceptions import TelegramUnauthorizedError
    from aiogram.utils.token import TokenValidationError

    from app.bot import COMMANDS, create_bot_and_dispatcher, netprobe

    # Маршрут проверяем делом: прямой путь, а если закрыт — прокси. Так бот работает и с VPN,
    # и без него: на машине с VPN прямой доступ закрыт, на сервере прокси может быть не нужен.
    if settings.BOT_AUTO_ROUTE:
        route, why = await netprobe.pick_route(settings.bot_proxy)
        settings.BOT_NO_PROXY = route is None
        settings.BOT_PROXY = route or ""
        log.info("Telegram: хожу %s", why)

    try:
        bot, dp, worker = create_bot_and_dispatcher(settings, session_factory, llm)
    except TokenValidationError:
        log.error("Бот не запущен: BOT_TOKEN записан неверно (нужен вид 123456:ABC...). "
                  "Возьмите токен в @BotFather. Сайт продолжает работать.")
        return BOT_FATAL
    except Exception as exc:
        # Сборка бота не ходит в сеть: сбой здесь — ошибка настроек, повтор не поможет.
        log.error("Бот не запущен: %s. Сайт продолжает работать.", safe_error(exc, settings))
        return BOT_FATAL
    worker_task = None
    polling_task = None
    watch_task = None
    try:
        me = await bot.get_me()  # сразу проверяем токен, чтобы ошибка была понятной
        log.info("Бот @%s запущен", me.username)
        await worker.recover()
        with contextlib.suppress(Exception):
            await bot.set_my_commands(COMMANDS)
        worker_task = asyncio.create_task(worker.run())
        polling_task = asyncio.create_task(dp.start_polling(bot, handle_signals=standalone))
        waiters = {polling_task}
        if settings.BOT_AUTO_ROUTE:
            # aiogram сам повторяет неудачный поллинг вечно, поэтому без сторожа бот может
            # часами висеть живым и немым. Сторож заметит и вернёт бота на другой маршрут.
            active = None if settings.BOT_NO_PROXY else settings.bot_proxy
            watch_task = asyncio.create_task(netprobe.watch(active))
            waiters.add(watch_task)
        done, _ = await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        if watch_task is not None and watch_task in done and not polling_task.done():
            log.warning("Связь с Telegram через %s пропала — перезапускаю бота и проверю другой путь. "
                        "Сайт продолжает работать.",
                        "прямой путь" if settings.BOT_NO_PROXY else "прокси")
            # Останавливаем опрос штатно: внутри у aiogram свой бесконечный цикл повторов, и одной
            # отмены задачи мало — старый цикл может остаться жить и тянуть обновления параллельно
            # с новым. В логе 03.12.2026 это было видно: счётчик попыток прежнего цикла продолжал
            # расти, когда супервизор уже запускал следующую попытку.
            with contextlib.suppress(Exception):
                await dp.stop_polling()
            with contextlib.suppress(BaseException):
                await asyncio.wait_for(polling_task, timeout=10)
            return BOT_RETRY
        polling_task.result()  # если бот упал сам — пробросим исключение в обработчики ниже
        return BOT_STOPPED
    except TelegramUnauthorizedError:
        log.error("Бот не запущен: Telegram не принял BOT_TOKEN (неверный или отозванный). "
                  "Проверьте токен в @BotFather. Сайт продолжает работать.")
        return BOT_FATAL
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # Чаще всего это сеть: api.telegram.org не отвечает напрямую и бот ходит через прокси.
        log.error("Бот остановлен из-за ошибки: %s. Сайт продолжает работать.", safe_error(exc, settings))
        return BOT_RETRY
    finally:
        for task in (polling_task, watch_task, worker_task):
            if task is not None and not task.done():
                task.cancel()
        for task in (polling_task, watch_task, worker_task):
            if task is not None:
                with contextlib.suppress(BaseException):
                    await task
        await bot.session.close()


async def run_bot_forever(settings: Settings, session_factory, llm, standalone: bool = False, *,
                          runner=None, sleep=asyncio.sleep, clock=time.monotonic) -> bool:
    """Перезапускает бота после сбоев сети или прокси. True: остановлен штатно.

    Зачем: 27.11.2026 бот отвалился на минуту вместе с прокси и больше не поднялся — сайт
    работал, заявки с формы сохранялись, а уведомления мастеру и ответы клиентам не уходили,
    пока процесс не перезапустят руками. Теперь пауза растёт с 5 секунд до 5 минут, а после
    долгой удачной работы счётчик попыток начинается заново. Неверный токен не повторяем:
    от повторов толку нет, человек должен увидеть ошибку в логе.
    """
    runner = runner or run_bot
    attempt = 0
    while True:
        started = clock()
        status = await runner(settings, session_factory, llm, standalone)
        if status == BOT_STOPPED:
            return True
        if status == BOT_FATAL:
            return False
        if clock() - started > BOT_RUN_OK_SEC:
            attempt = 0  # бот работал долго, значит сбой новый, а не продолжение прошлого
        delay = bot_retry_delay(attempt)
        attempt += 1
        log.warning("Повторю запуск бота через %s с (попытка %s). Сайт продолжает работать.", delay, attempt)
        await sleep(delay)

if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
