"""Middleware: сессия БД, пользователь, сборка альбомов."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject, Update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot import texts
from app.config import Settings
from app.services import users

Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]


class DbSessionMiddleware(BaseMiddleware):
    """Открывает сессию БД на время обработки одного апдейта: handler получает `session`."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]):
        self.session_factory = session_factory

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        async with self.session_factory() as session:
            data["session"] = session
            return await handler(event, data)


class UserMiddleware(BaseMiddleware):
    """Создаёт или загружает пользователя (handler получает `user`). Забаненным отвечает одной фразой."""

    def __init__(self, settings: Settings):
        self.settings = settings

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)
        user, created = await users.get_or_create(
            data["session"], tg_user.id, tg_user.username, tg_user.first_name, self.settings
        )
        data["user"] = user
        data["user_created"] = created
        data["is_admin"] = tg_user.id in self.settings.admin_ids
        if user.is_banned and isinstance(event, Update):
            # оплату забаненного отклонит сам хендлер pre_checkout, остальное здесь
            if event.message and not event.message.successful_payment:
                await event.message.answer(texts.BANNED)
                return None
            if event.callback_query:
                await event.callback_query.answer(texts.BANNED, show_alert=True)
                return None
        return await handler(event, data)


class AlbumMiddleware(BaseMiddleware):
    """Собирает фото из одного альбома (media_group) в список и отдаёт хендлеру одной пачкой."""

    def __init__(self, latency: float = 0.8):
        self.latency = latency
        self._albums: dict[str, list[Message]] = {}

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        if not isinstance(event, Message) or not event.media_group_id:
            data["album"] = [event]
            return await handler(event, data)
        group = event.media_group_id
        if group in self._albums:
            self._albums[group].append(event)  # первый апдейт альбома сам вызовет хендлер
            return None
        self._albums[group] = [event]
        await asyncio.sleep(self.latency)  # ждём остальные фото альбома
        album = sorted(self._albums.pop(group), key=lambda m: m.message_id)
        data["album"] = album
        return await handler(album[0], data)

