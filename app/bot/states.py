"""Шаги сценариев бота (FSM aiogram)."""

from aiogram.fsm.state import State, StatesGroup


class MakeVideo(StatesGroup):
    template = State()
    photos = State()
    aspect = State()
    caption_mode = State()
    caption_input = State()
    confirm = State()


class CalcRoom(StatesGroup):
    """Калькулятор в боте: размеры парной, площадь полков, результат."""

    length = State()
    width = State()
    height = State()
    shelves = State()


class LeaveLead(StatesGroup):
    """Заявка на замер: имя, телефон, что за баня, подтверждение."""

    name = State()
    phone = State()
    comment = State()
    confirm = State()
