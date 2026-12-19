import asyncio

from aiogram.methods import AnswerCallbackQuery, SendMessage
from sqlalchemy import select

from app.bot import texts
from app.models import Job, User
from tests import tg


def buttons(method):
    kb = method.reply_markup
    return [b.callback_data for row in kb.inline_keyboard for b in row] if kb else []


async def test_start_creates_user(env, session_factory, settings):
    _, feed, rec, _ = env
    await feed(tg.message(text="/start"))
    async with session_factory() as s:
        user = await s.scalar(select(User).where(User.tg_id == 555))
    assert user is not None and user.free_left == settings.FREE_GENERATIONS
    assert "make" in buttons(rec.of(SendMessage)[-1])


async def go_to_photos(feed, template="simple"):
    await feed(tg.message(text="/start"))
    await feed(tg.callback("make"))
    await feed(tg.callback(f"tpl:{template}"))


async def test_full_flow_creates_job(env, session_factory):
    _, feed, rec, worker = env
    await go_to_photos(feed)
    await feed(tg.message(photo=True))
    await feed(tg.message(document=("photo.png", "image/png")))
    assert any("Принято 2 из 10" in t for t in rec.texts())
    await feed(tg.callback("photos_done"))
    await feed(tg.callback("asp:9:16"))
    await feed(tg.callback("cap:none"))
    confirm = rec.of(SendMessage)[-1]
    assert "Спишется: 1 бесплатный ролик" in confirm.text and "go" in buttons(confirm)
    await feed(tg.callback("go"))
    async with session_factory() as s:
        job = await s.scalar(select(Job))
    assert job.photo_count == 2 and (job.cost_free, job.cost_credits) == (1, 0) and job.aspect.value == "9:16"
    assert worker.queued == [job.id]
    assert any(t.startswith("⏳ В очереди, вы 1-й") for t in rec.texts())


async def test_heic_document_rejected(env):
    _, feed, rec, _ = env
    await go_to_photos(feed)
    await feed(tg.message(document=("IMG_0001.HEIC", "image/heic")))
    assert texts.NOT_AN_IMAGE in rec.texts()


async def test_too_many_photos(env, settings):
    settings.MAX_PHOTOS = 3
    _, feed, rec, _ = env
    await go_to_photos(feed)
    for _ in range(4):
        await feed(tg.message(photo=True))
    assert texts.TOO_MANY_PHOTOS.format(max=3) in rec.texts()


async def test_before_after_needs_exactly_two(env):
    _, feed, rec, _ = env
    await go_to_photos(feed, "before_after")
    await feed(tg.message(photo=True))
    await feed(tg.callback("photos_done"))
    alert = rec.of(AnswerCallbackQuery)[-1]
    assert alert.show_alert and alert.text == texts.NEED_TWO_PHOTOS.format(n=1)


async def test_zero_balance_shows_topup(env, session, user):
    user.free_left = 0
    await session.commit()
    _, feed, rec, _ = env
    await go_to_photos(feed)
    await feed(tg.message(photo=True))
    await feed(tg.callback("photos_done"))
    await feed(tg.callback("asp:1:1"))
    await feed(tg.callback("cap:none"))
    kb = buttons(rec.of(SendMessage)[-1])
    assert "topup" in kb and "go" not in kb


async def test_album_collected_in_one_batch(env, tg_bot):
    dp, feed, rec, _ = env
    await go_to_photos(feed)
    await asyncio.gather(*(feed(tg.message(photo=True, media_group_id="album-1")) for _ in range(3)))
    state = dp.fsm.get_context(bot=tg_bot, chat_id=555, user_id=555)
    assert len((await state.get_data())["photos"]) == 3
    counters = [t for t in rec.texts() if t.startswith("Принято")]
    assert counters == ["Принято 3 из 10 📸"]


async def test_ai_caption_flow(env):
    dp, feed, rec, _ = env
    await go_to_photos(feed)
    await feed(tg.message(photo=True))
    await feed(tg.callback("photos_done"))
    await feed(tg.callback("asp:9:16"))
    await feed(tg.callback("cap:ai"))
    await feed(tg.message(text="парилка из липы, полок 3 яруса"))
    assert any(t.startswith("Подпись:") for t in rec.texts())
    await feed(tg.callback("ai:take"))
    assert "Подпись: Парилка липы полок яруса" in rec.of(SendMessage)[-1].text


async def test_free_text_goes_to_assistant(env):
    _, feed, rec, _ = env
    await feed(tg.message(text="какой формат для тикток?"))
    assert "9:16" in rec.texts()[-1]


async def test_commands_work_inside_flow_and_stale_buttons(env):
    _, feed, rec, _ = env
    await go_to_photos(feed)
    await feed(tg.message(text="/balance"))
    assert rec.texts()[-1].startswith("💰 Баланс")
    await feed(tg.callback("go"))  # кнопка из старого сообщения
    assert rec.of(AnswerCallbackQuery)[-1].text == texts.STALE_BUTTON
