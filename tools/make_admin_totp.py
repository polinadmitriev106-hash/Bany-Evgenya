"""Секрет и QR-код для второго фактора админки.

Второй фактор — это код из приложения-аутентификатора вдобавок к токену из настроек.
Код меняется каждые 30 секунд, в файле настроек его нет: утечка одного токена больше
не открывает заявки клиентов.

Запуск из корня проекта:
    python tools/make_admin_totp.py --qr      # картинка с QR: data/admin-totp-qr.png
    python tools/make_admin_totp.py --write   # включить второй фактор в .env
    python tools/make_admin_totp.py --write --show   # и показать секрет для ручного ввода
    python tools/make_admin_totp.py --new     # завести новый секрет (замена, не добавление)
    python tools/make_admin_totp.py --code    # код, который сейчас должен быть на телефоне

Как завести второй фактор впервые:
    1) --qr: инструмент заведёт новый секрет и положит картинку с QR-кодом;
    2) в приложении-аутентификаторе (Google Authenticator, Aegis, 1Password) нажмите «+»
       и выберите «Сканировать QR-код», наведите камеру на картинку;
    3) --write: секрет из шага 1 уйдёт в .env, второй фактор включится;
    4) перезапустите сайт и проверьте --code: код должен совпасть с тем, что на телефоне.

Добавить второе устройство (или сохранить ключ в менеджер паролей): просто --qr — пока
второй фактор уже включён, рисуется картинка для действующего секрета, и запись на телефоне
продолжает работать. Новый секрет — только с --new: он заменит старый, и все устройства
придётся завести заново.

Потеряли телефон — очистите строку ADMIN_TOTP_SECRET в .env: вход снова будет по одному
токену. После этого заведите новый секрет на новом телефоне.
"""

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.services import totp  # noqa: E402

ENV = ROOT / ".env"
KEY = "ADMIN_TOTP_SECRET"
# секрет между шагами «нарисовали QR» и «включили» живёт здесь и удаляется после включения
PENDING = ROOT / "data" / "admin-totp-pending.txt"
QR = ROOT / "data" / "admin-totp-qr.png"


def write_secret(secret: str) -> str:
    """Ставит секрет в .env. Возвращает, что сделали: заменили или дописали."""
    lines = ENV.read_text(encoding="utf-8").splitlines()
    replaced = False
    for i, line in enumerate(lines):
        if line.startswith(f"{KEY}="):
            lines[i] = f"{KEY}={secret}"
            replaced = True
            break
    if not replaced:
        lines.append("")
        lines.append("# Второй фактор админки: секрет для приложения-аутентификатора")
        lines.append(f"{KEY}={secret}")
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "заменил" if replaced else "дописал"


def draw_qr(secret: str, settings, path: pathlib.Path) -> None:
    """Картинка с QR: её наводит камера приложения — так секрет не надо перепечатывать.

    error="h" — максимальный запас на исправление ошибок: камера телефона читает код даже
    с бликом на экране и под углом. scale=12 — крупные клетки: с экрана монитора снимать
    мелкий QR трудно, камера не успевает навестись.
    """
    import segno

    path.parent.mkdir(parents=True, exist_ok=True)
    segno.make(totp.uri(secret, settings.SITE_NAME), error="h").save(path, scale=12, border=4)


def main() -> int:
    ap = argparse.ArgumentParser(description="Секрет и QR-код для второго фактора админки")
    ap.add_argument("--qr", action="store_true", help="нарисовать QR-код в data/admin-totp-qr.png")
    ap.add_argument("--write", action="store_true", help="включить второй фактор: записать секрет в .env")
    ap.add_argument("--new", action="store_true", help="завести новый секрет вместо действующего")
    ap.add_argument("--show", action="store_true", help="показать секрет в терминале (для ручного ввода)")
    ap.add_argument("--code", action="store_true", help="показать код, который сейчас на телефоне")
    args = ap.parse_args()

    settings = get_settings()

    if args.code:
        if not settings.ADMIN_TOTP_SECRET:
            print("Второй фактор выключен: ADMIN_TOTP_SECRET в .env пуст")
            return 1
        print(f"код сейчас: {totp.code_now(settings.ADMIN_TOTP_SECRET)}")
        print("если приложение показывает другой — синхронизируйте время на телефоне")
        return 0

    if args.new:
        secret = totp.new_secret()
    else:
        # Действующий секрет важнее всего: пока второй фактор включён, картинка должна быть
        # для него же, иначе запись на телефоне перестанет подходить.
        secret = settings.ADMIN_TOTP_SECRET.strip()
        if not secret:
            secret = PENDING.read_text(encoding="utf-8").strip() if PENDING.is_file() else ""
        if not secret:
            secret = totp.new_secret()
    already_in_use = bool(settings.ADMIN_TOTP_SECRET.strip()) and not args.new

    if args.qr:
        draw_qr(secret, settings, QR)
        if already_in_use:
            print(f"картинка с QR: {QR}")
            print("Это действующий секрет: запись, уже заведённая на телефоне, продолжит работать.")
            print("Отсканируйте картинку на втором устройстве и удалите файл — в нём лежит ключ.")
        else:
            PENDING.parent.mkdir(parents=True, exist_ok=True)
            PENDING.write_text(secret + "\n", encoding="utf-8")
            print(f"картинка с QR: {QR}")
            print("Отсканируйте её приложением-аутентификатором, потом включите: --write")
            print("После включения картинку и файл data/admin-totp-pending.txt можно удалить.")
        if args.show:
            print(f"секрет для ручного ввода: {secret}")
        return 0

    if args.write:
        if already_in_use:
            print("Второй фактор уже включён: секрет менять не нужно, запись на телефоне остаётся.")
            print(f"Код сейчас: {totp.code_now(secret)}")
            return 0
        print(f"В .env {write_secret(secret)}.")
        PENDING.unlink(missing_ok=True)
        if QR.is_file():
            print(f"Секрет тот же, что на картинке {QR} — отсканируйте её, если ещё не сделали.")
        if args.show:
            print(f"секрет для ручного ввода: {secret}")
        print("Перезапустите сайт и проверьте вход.")
        return 0

    print("Новый секрет для приложения-аутентификатора:")
    print(f"    {secret}")
    print()
    print("Ссылка для приложения (otpauth://, годится для QR):")
    print(f"    {totp.uri(secret, settings.SITE_NAME)}")
    print()
    print("В .env не записан. Нужен QR — запустите с --qr, включить — с --write.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
