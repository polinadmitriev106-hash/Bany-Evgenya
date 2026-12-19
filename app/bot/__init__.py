"""Сборка бота и диспетчера aiogram."""

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.llm.base import LLMProvider

log = logging.getLogger(__name__)

COMMANDS = [
    BotCommand(command="start", description="Начать"),
    BotCommand(command="calculator", description="Рассчитать стоимость"),
    BotCommand(command="order", description="Заявка на замер"),
    BotCommand(command="make", description="Ролик из фото"),
    BotCommand(command="balance", description="Баланс"),
    BotCommand(command="history", description="Мои ролики"),
    BotCommand(command="cabinet", description="Личный кабинет"),
    BotCommand(command="topup", description="Пополнить"),
    BotCommand(command="privacy", description="Мои данные"),
    BotCommand(command="help", description="Помощь"),
]


def build_dispatcher(settings: Settings, session_factory: async_sessionmaker[AsyncSession],
                     llm: LLMProvider, worker) -> Dispatcher:
    from app.bot.handlers import (
        admin,
        assistant,
        balance,
        cabinet,
        calculator,
        lead,
        make_video,
        payments,
        privacy,
        start,
        video_finish,
    )
    from app.bot.middlewares import DbSessionMiddleware, UserMiddleware

    dp = Dispatcher(storage=MemoryStorage())
    # эти объекты aiogram передаёт в хендлеры по имени аргумента
    dp["settings"] = settings
    dp["llm"] = llm
    dp["worker"] = worker
    dp.update.outer_middleware(DbSessionMiddleware(session_factory))
    dp.update.outer_middleware(UserMiddleware(settings))
    # порядок важен: assistant последним, он ловит любой свободный текст.
    # Роутеры берём свежими (create_router): при перезапуске бота диспетчер собирается заново,
    # а один и тот же Router нельзя прицепить к двум диспетчерам — иначе RuntimeError и бот не встанет.
    for module in (start, admin, calculator, lead, make_video, video_finish, payments, balance, cabinet,
                   privacy, assistant):
        dp.include_router(module.create_router())
    return dp


def create_bot(settings: Settings) -> Bot:
    """Бот для опроса. Учитывает прокси: aiohttp системный прокси не подхватывает."""
    proxy = settings.bot_proxy
    # parse_mode не задаём: все тексты обычные, разметка из ответов ИИ ничего не сломает
    props = DefaultBotProperties(link_preview_is_disabled=True)
    if proxy:
        log.info("Бот ходит в Telegram через прокси %s", proxy)
        return Bot(settings.BOT_TOKEN, session=AiohttpSession(proxy=proxy), default=props)
    return Bot(settings.BOT_TOKEN, default=props)


def make_bot(settings: Settings) -> Bot:
    """Отдельный бот для разовых отправок (уведомления о заявках).

    Обязательно тот же прокси, что у основного бота: иначе на машинах с VPN
    уведомления молча падают с TelegramNetworkError.
    """
    proxy = settings.bot_proxy
    props = DefaultBotProperties(link_preview_is_disabled=True)
    if proxy:
        return Bot(settings.BOT_TOKEN, session=AiohttpSession(proxy=proxy), default=props)
    return Bot(settings.BOT_TOKEN, default=props)


def create_bot_and_dispatcher(settings: Settings, session_factory, llm: LLMProvider):
    """Бот, диспетчер и воркер очереди (воркер всегда живёт вместе с ботом)."""
    from app.services.worker import JobWorker

    bot = create_bot(settings)
    worker = JobWorker(bot, settings, session_factory)
    dp = build_dispatcher(settings, session_factory, llm, worker)
    return bot, dp, worker
