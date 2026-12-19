"""Сценарий «Сделать ролик», шаги 1-3: шаблон, фото, формат.
Шаг 4 (подпись), подтверждение и запуск лежат в video_finish.py."""

import asyncio
from collections import defaultdict
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards, texts
from app.bot.middlewares import AlbumMiddleware
from app.bot.states import MakeVideo
from app.config import Settings
from app.video.registry import default_provider_name, is_ai

album_middleware = AlbumMiddleware()

ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}
# фото из одного альбома приходят почти одновременно: замок не даёт потерять ни одно
_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


def max_photos(data: dict, settings: Settings) -> int:
    if data.get("template") == "before_after":
        return 2
    if is_ai(data.get("provider", "demo")):
        return min(settings.AI_MAX_PHOTOS, settings.MAX_PHOTOS)
    return settings.MAX_PHOTOS


async def start_flow(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(MakeVideo.template)
    await message.answer(texts.CHOOSE_TEMPLATE, reply_markup=keyboards.templates())


def extract_photo(msg: Message, settings: Settings) -> tuple[str | None, str | None]:
    """Возвращает (file_id, None) или (None, текст_ошибки)."""
    limit = settings.MAX_PHOTO_MB * 1024 * 1024
    if msg.photo:
        best = msg.photo[-1]  # самый большой размер
        if best.file_size and best.file_size > limit:
            return None, texts.PHOTO_TOO_BIG.format(mb=settings.MAX_PHOTO_MB)
        return best.file_id, None
    doc = msg.document
    if doc is None:
        return None, texts.SEND_PHOTO_NOT_TEXT
    ext = Path(doc.file_name or "").suffix.lower()
    if (doc.mime_type or "").lower() not in ALLOWED_MIME and ext not in ALLOWED_EXT:
        return None, texts.NOT_AN_IMAGE  # HEIC и прочие форматы
    if doc.file_size and doc.file_size > limit:
        return None, texts.PHOTO_TOO_BIG.format(mb=settings.MAX_PHOTO_MB)
    return doc.file_id, None


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="make_video")
    router.message.middleware(album_middleware)

    @router.message(Command("make"))
    async def cmd_make(message: Message, state: FSMContext) -> None:
        await start_flow(message, state)

    @router.callback_query(F.data == "make")
    async def cb_make(callback: CallbackQuery, state: FSMContext) -> None:
        await callback.answer()
        await start_flow(callback.message, state)

    @router.callback_query(MakeVideo.template, F.data.startswith("tpl:"))
    async def cb_template(callback: CallbackQuery, state: FSMContext, settings: Settings) -> None:
        template = callback.data.split(":", 1)[1]
        if template not in texts.TEMPLATE_NAMES:
            await callback.answer()
            return
        await state.update_data(template=template, photos=[], provider=default_provider_name(settings))
        await state.set_state(MakeVideo.photos)
        await callback.answer()
        data = await state.get_data()
        text = texts.SEND_PHOTOS_BA if template == "before_after" else texts.SEND_PHOTOS.format(
            min=settings.MIN_PHOTOS, max=max_photos(data, settings))
        await callback.message.edit_text(text, reply_markup=keyboards.photos_done())

    @router.message(MakeVideo.photos, F.photo | F.document)
    async def on_photos(message: Message, state: FSMContext, settings: Settings, album: list[Message]) -> None:
        async with _locks[message.chat.id]:
            data = await state.get_data()
            photos: list[str] = list(data.get("photos", []))
            limit = max_photos(data, settings)
            errors: set[str] = set()
            for msg in album:
                file_id, error = extract_photo(msg, settings)
                if error:
                    errors.add(error)
                elif len(photos) >= limit:
                    errors.add(texts.TOO_MANY_PHOTOS.format(max=limit))
                else:
                    photos.append(file_id)
            await state.update_data(photos=photos)
            for error in errors:
                await message.answer(error)
            if len(photos) == len(data.get("photos", [])):
                return
            counter = texts.PHOTOS_COUNTER.format(n=len(photos), max=limit)
            counter_id = data.get("counter_msg_id")
            if counter_id:
                try:
                    await message.bot.edit_message_text(counter, chat_id=message.chat.id, message_id=counter_id,
                                                        reply_markup=keyboards.photos_done())
                    return
                except Exception:
                    pass  # старое сообщение не редактируется: пришлём новое
            sent = await message.answer(counter, reply_markup=keyboards.photos_done())
            await state.update_data(counter_msg_id=sent.message_id)

    @router.message(MakeVideo.photos, ~F.text.startswith("/"))  # команды обработают другие роутеры
    async def on_photos_text(message: Message) -> None:
        await message.answer(texts.SEND_PHOTO_NOT_TEXT, reply_markup=keyboards.photos_done())

    @router.callback_query(MakeVideo.photos, F.data == "photos_done")
    async def cb_photos_done(callback: CallbackQuery, state: FSMContext, settings: Settings) -> None:
        data = await state.get_data()
        n = len(data.get("photos", []))
        if data.get("template") == "before_after" and n != 2:
            await callback.answer(texts.NEED_TWO_PHOTOS.format(n=n), show_alert=True)
            return
        if n < settings.MIN_PHOTOS:
            await callback.answer(texts.NEED_MORE_PHOTOS.format(min=settings.MIN_PHOTOS), show_alert=True)
            return
        await callback.answer()
        await state.set_state(MakeVideo.aspect)
        await callback.message.answer(texts.CHOOSE_ASPECT, reply_markup=keyboards.aspects())

    @router.callback_query(MakeVideo.aspect, F.data.startswith("asp:"))
    async def cb_aspect(callback: CallbackQuery, state: FSMContext) -> None:
        aspect = callback.data.split(":", 1)[1]
        if aspect not in ("9:16", "1:1", "16:9"):
            await callback.answer()
            return
        await state.update_data(aspect=aspect)
        await state.set_state(MakeVideo.caption_mode)
        await callback.answer()
        await callback.message.edit_text(texts.CHOOSE_CAPTION, reply_markup=keyboards.caption_modes())

    return router
