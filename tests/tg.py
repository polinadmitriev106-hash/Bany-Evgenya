"""Конструкторы апдейтов Telegram для тестов хендлеров."""

import itertools
from datetime import datetime

from aiogram.types import CallbackQuery, Chat, Document, Message, PhotoSize, PreCheckoutQuery, SuccessfulPayment, Update

from tests.conftest import tg_user

_ids = itertools.count(1)


def message(uid=555, text=None, photo=False, document=None, media_group_id=None, successful_payment=None,
            file_size=1000) -> Update:
    kw = {}
    if photo:
        n = next(_ids)
        kw["photo"] = [PhotoSize(file_id=f"small-{n}", file_unique_id=f"s{n}", width=90, height=160),
                       PhotoSize(file_id=f"photo-{n}", file_unique_id=f"u{n}", width=1080, height=1920,
                                 file_size=file_size)]
    if document:
        n = next(_ids)
        kw["document"] = Document(file_id=f"doc-{n}", file_unique_id=f"d{n}", file_name=document[0],
                                  mime_type=document[1], file_size=file_size)
    msg = Message(message_id=next(_ids), date=datetime.now(), chat=Chat(id=uid, type="private"),
                  from_user=tg_user(uid), text=text, media_group_id=media_group_id,
                  successful_payment=successful_payment, **kw)
    return Update(update_id=next(_ids), message=msg)


def callback(data: str, uid=555) -> Update:
    msg = Message(message_id=next(_ids), date=datetime.now(), chat=Chat(id=uid, type="private"), text="...")
    cq = CallbackQuery(id=str(next(_ids)), from_user=tg_user(uid), chat_instance="ci", data=data, message=msg)
    return Update(update_id=next(_ids), callback_query=cq)


def pre_checkout(payload: str, amount: int, currency="RUB", uid=555) -> Update:
    q = PreCheckoutQuery(id=str(next(_ids)), from_user=tg_user(uid), currency=currency, total_amount=amount,
                         invoice_payload=payload)
    return Update(update_id=next(_ids), pre_checkout_query=q)


def paid(payload: str, amount: int, charge: str, uid=555, currency="RUB") -> Update:
    sp = SuccessfulPayment(currency=currency, total_amount=amount, invoice_payload=payload,
                           telegram_payment_charge_id=charge, provider_payment_charge_id="prov-" + charge)
    return message(uid=uid, successful_payment=sp)
