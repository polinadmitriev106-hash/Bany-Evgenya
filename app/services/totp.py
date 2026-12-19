"""Второй фактор для админки: код из приложения-аутентификатора (TOTP, RFC 6238).

Одного токена мало: он лежит в файле настроек, попадает в переписку и в бэкапы, и кто его
увидел — тот админ. Код из телефона меняется каждые 30 секунд и в файле не хранится.

Секрет для приложения — `ADMIN_TOTP_SECRET` в `.env`. Пусто = второго фактора нет: так удобно
на время локальной разработки, но перед публикацией его включают. Потеряли телефон — очистите
эту строку в `.env`, и вход снова будет по одному токену (и заведите новый секрет).
"""

import hmac
import logging
import secrets
import time
from base64 import b32encode

import pyotp

log = logging.getLogger(__name__)

STEP = 30  # окно кода в секундах, стандарт для приложений-аутентификаторов
DIGITS = 6
WINDOW = 1  # принимаем и соседний шаг: часы на телефоне могут отставать на несколько секунд
ISSUER = "Отделка бань"

# Принятые коды: код -> шаг времени, в котором он сработал. Один код — один вход: если код
# подсмотрели и повторили в те же 30 секунд, второй раз он не пройдёт. Живёт в памяти и
# обнуляется при перезапуске — это не граница безопасности, а способ закрыть окно повтора.
_used: dict[str, int] = {}


def new_secret() -> str:
    """Новый секрет для приложения-аутентификатора: 160 бит в base32, как принято в RFC 6238."""
    return b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def normalized(secret: str) -> str:
    """Секрет в том виде, в каком его понимает pyotp: без пробелов и в верхнем регистре."""
    return (secret or "").strip().replace(" ", "").upper()


def _totp(secret: str) -> pyotp.TOTP:
    return pyotp.TOTP(normalized(secret), digits=DIGITS, interval=STEP)


def uri(secret: str, name: str) -> str:
    """Ссылка otpauth:// — её приложение-аутентификатор понимает и по ней заводит запись."""
    return _totp(secret).provisioning_uri(name=name, issuer_name=ISSUER)


def code_now(secret: str, now: float | None = None) -> str:
    """Код, который сейчас на телефоне. Нужен инструменту выдачи секрета и тестам."""
    return _totp(secret).at((time.time() if now is None else now) // STEP * STEP)


def verify(secret: str, code: str, *, now: float | None = None) -> bool:
    """Подходит ли код к секрету. Сравнение — постоянное по времени, повтор кода не пускаем."""
    secret = normalized(secret)
    code = (code or "").strip().replace(" ", "").replace("-", "")
    if not secret or not code.isdigit() or len(code) != DIGITS:
        return False
    moment = time.time() if now is None else now
    step = int(moment // STEP)
    totp = _totp(secret)
    for offset in range(-WINDOW, WINDOW + 1):
        # свой расчёт вместо pyotp.verify: нужно знать, на каком шаге код совпал,
        # чтобы не пустить его второй раз
        if hmac.compare_digest(totp.at((step + offset) * STEP), code):
            if _used.get(code) == step + offset:
                log.warning("Второй фактор: код уже использован, вход не пускаю")
                return False
            _used[code] = step + offset
            forget_old(step)
            return True
    return False


def forget_old(step: int) -> None:
    """Убирает из памяти коды, окно которых давно прошло: иначе словарь рос бы без предела."""
    border = step - WINDOW * 2
    for code in [code for code, used_step in _used.items() if used_step < border]:
        _used.pop(code, None)


def clear_used() -> None:
    """Забыть принятые коды (нужно тестам: состояние живёт в модуле)."""
    _used.clear()
