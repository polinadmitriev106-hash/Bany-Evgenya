"""Калькулятор стоимости в боте.

Считает тем же кодом, что и /calculator на сайте (app/web/calculator.py):
размеры парной → смета по прайсу. Цифры с сайтом не расходятся.
"""

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards, texts
from app.bot.states import CalcRoom
from app.config import Settings
from app.web import calculator

LIMITS = {"length": (0.1, 30.0), "width": (0.1, 30.0), "height": (0.1, 5.0)}


def _number(text: str | None) -> float | None:
    """«2,5» и «2.5» — оба варианта. Не число — None."""
    if not text:
        return None
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None


async def _ask(callback_or_message, state: FSMContext, step: str) -> None:
    """Задаёт следующий вопрос: у callback и у message отправка разная."""
    prompts = {
        "length": texts.CALC_START,
        "width": texts.CALC_WIDTH,
        "height": texts.CALC_HEIGHT,
        "shelves": texts.CALC_SHELVES,
    }
    await state.set_state(getattr(CalcRoom, step))
    target = getattr(callback_or_message, "message", callback_or_message)
    await target.answer(prompts[step])


def create_router() -> Router:
    """Свежий роутер на каждый вызов: диспетчер пересобирается при перезапуске бота,
    а один и тот же Router нельзя прицепить к двум диспетчерам (aiogram 3)."""
    router = Router(name="calculator")

    @router.message(Command("calculator"))
    async def cmd_calc(message: Message, state: FSMContext) -> None:
        await state.clear()
        await _ask(message, state, "length")

    @router.callback_query(F.data == "calc")
    async def cb_calc(callback: CallbackQuery, state: FSMContext) -> None:
        await callback.answer()
        await state.clear()
        await _ask(callback, state, "length")

    @router.message(CalcRoom.length, F.text)
    async def on_length(message: Message, state: FSMContext) -> None:
        value = _number(message.text)
        if value is None or not LIMITS["length"][0] <= value <= LIMITS["length"][1]:
            await message.answer(texts.CALC_BAD_NUMBER)
            return
        await state.update_data(length=value)
        await _ask(message, state, "width")

    @router.message(CalcRoom.width, F.text)
    async def on_width(message: Message, state: FSMContext) -> None:
        value = _number(message.text)
        if value is None or not LIMITS["width"][0] <= value <= LIMITS["width"][1]:
            await message.answer(texts.CALC_BAD_NUMBER)
            return
        await state.update_data(width=value)
        await _ask(message, state, "height")

    @router.message(CalcRoom.height, F.text)
    async def on_height(message: Message, state: FSMContext) -> None:
        value = _number(message.text)
        if value is None or not LIMITS["height"][0] <= value <= LIMITS["height"][1]:
            await message.answer(texts.CALC_BAD_NUMBER)
            return
        await state.update_data(height=value)
        await _ask(message, state, "shelves")

    @router.message(CalcRoom.shelves, F.text)
    async def on_shelves(message: Message, state: FSMContext, settings: Settings) -> None:
        value = _number(message.text)
        if value is None or not 0 <= value <= 60:
            await message.answer(texts.CALC_BAD_NUMBER)
            return

        data = await state.get_data()
        await state.clear()

        form = calculator.parse_form({
            "p_len": str(data["length"]), "p_wid": str(data["width"]),
            "p_hgt": str(data["height"]), "shelves": str(value),
        })
        result = calculator.compute(form)
        # ссылку даём только на настоящий сайт: localhost клиенту бесполезен
        more = (texts.CALC_MORE_SITE.format(url=settings.site_url) if settings.site_is_public
                else texts.CALC_MORE_NO_SITE)
        await message.answer(
            texts.CALC_RESULT.format(
                total=calculator.money(result["total"]),
                len=calculator.num_text(data["length"]),
                wid=calculator.num_text(data["width"]),
                hgt=calculator.num_text(data["height"]),
                shelves=calculator.num_text(value),
                more=more,
            ),
            reply_markup=keyboards.calc_result(),
        )

    @router.message(StateFilter(CalcRoom), ~F.text)
    async def on_not_text(message: Message) -> None:
        await message.answer(texts.CALC_BAD_NUMBER)

    return router
