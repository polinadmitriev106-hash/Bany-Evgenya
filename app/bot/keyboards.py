"""Inline-клавиатуры бота."""

from aiogram.types import InlineKeyboardButton as Btn
from aiogram.types import InlineKeyboardMarkup

from app.bot import texts
from app.config import PACKAGES


def _kb(rows: list[list[Btn]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


CANCEL = Btn(text="✖️ Отмена", callback_data="cancel")


def main_menu() -> InlineKeyboardMarkup:
    return _kb([
        [Btn(text="🧮 Калькулятор", callback_data="calc"), Btn(text="📝 Заявка на замер", callback_data="lead")],
        [Btn(text="🎬 Сделать ролик", callback_data="make")],
        [Btn(text="💰 Баланс", callback_data="balance"), Btn(text="🧾 Кабинет", callback_data="cabinet")],
        [Btn(text="❓ Помощь", callback_data="help")],
    ])


def calc_result() -> InlineKeyboardMarkup:
    return _kb([
        [Btn(text="📝 Заявка на замер", callback_data="lead")],
        [Btn(text="🧮 Ещё расчёт", callback_data="calc")],
        [CANCEL],
    ])


# у заявки своя отмена: у неё другое сообщение, чем у отмены ролика
LEAD_CANCEL = Btn(text="✖️ Отмена", callback_data="lead:cancel")


def lead_comment() -> InlineKeyboardMarkup:
    return _kb([[Btn(text="Пропустить", callback_data="lead:skip")], [LEAD_CANCEL]])


def lead_confirm() -> InlineKeyboardMarkup:
    return _kb([[Btn(text="✅ Отправить", callback_data="lead:send")], [LEAD_CANCEL]])


def templates() -> InlineKeyboardMarkup:
    return _kb([[Btn(text=name, callback_data=f"tpl:{code}")] for code, name in texts.TEMPLATE_NAMES.items()]
               + [[CANCEL]])


def photos_done() -> InlineKeyboardMarkup:
    return _kb([[Btn(text="✅ Готово", callback_data="photos_done")], [CANCEL]])


def aspects() -> InlineKeyboardMarkup:
    return _kb([
        [Btn(text="📱 9:16", callback_data="asp:9:16"), Btn(text="⬛ 1:1", callback_data="asp:1:1"),
         Btn(text="🖥 16:9", callback_data="asp:16:9")],
        [CANCEL],
    ])


def caption_modes() -> InlineKeyboardMarkup:
    return _kb([
        [Btn(text="✍️ Написать самому", callback_data="cap:own")],
        [Btn(text="🤖 Придумает ИИ", callback_data="cap:ai")],
        [Btn(text="Без подписи", callback_data="cap:none")],
        [CANCEL],
    ])


def ai_variant(can_retry: bool) -> InlineKeyboardMarkup:
    row = [Btn(text="✅ Беру", callback_data="ai:take")]
    if can_retry:
        row.insert(0, Btn(text="🔁 Ещё вариант", callback_data="ai:again"))
    return _kb([row, [CANCEL]])


def confirm(can_pay: bool, ai_toggle: str | None) -> InlineKeyboardMarkup:
    """ai_toggle: подпись кнопки переключения обычный/ИИ-ролик (None = кнопки нет)."""
    first = Btn(text="🚀 Запустить", callback_data="go") if can_pay else Btn(text="💰 Пополнить",
                                                                          callback_data="topup")
    rows = [[first]]
    if ai_toggle:
        rows.append([Btn(text=ai_toggle, callback_data="toggle_ai")])
    rows.append([CANCEL])
    return _kb(rows)


def topup_button() -> InlineKeyboardMarkup:
    return _kb([[Btn(text="💰 Пополнить", callback_data="topup")]])


def packages() -> InlineKeyboardMarkup:
    return _kb([[Btn(text=f"{p.title}: {p.price_rub} ₽", callback_data=f"pay:{p.code}")] for p in PACKAGES])


def history(items: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    return _kb([[Btn(text=f"🔁 Прислать ещё раз: {label}", callback_data=f"resend:{job_id}")]
                for job_id, label in items])


def delete_confirm() -> InlineKeyboardMarkup:
    return _kb([[Btn(text="🗑 Да, удалить", callback_data="delme:yes")], [CANCEL]])
