"""Резервные копии базы заявок.

Заявки клиентов существуют в одном экземпляре — в файле SQLite. Умрёт диск или папка
будет испорчена, и телефоны клиентов пропадут вместе с проектом. Поэтому копия делается
сама: при запуске приложения и дальше раз в сутки (см. app/__main__.py), а также вручную
(tools/backup_db.py).

Копии кладутся ВНЕ папки проекта. Иначе смысл терялся бы: папку проекта легко скопировать
на флешку или отдать подрядчику целиком, и копии с телефонами клиентов уехали бы вместе с ней.
Второе место (BACKUP_DIR_2) — это уже другой диск: копия на том же диске не спасает, если
диск умрёт целиком.

Копирование идёт через штатный механизм SQLite (`Connection.backup`), а не копированием
файла: он согласован, даже если в этот момент приходит заявка.

Если задан BACKUP_PASSWORD, копия сохраняется зашифрованной (PBKDF2-HMAC-SHA256 + AES-256-GCM
из библиотеки cryptography). Тогда открытых копий на диске не остаётся: унести папку с копиями
без пароля бесполезно. Пароль лежит в .env рядом с базой, поэтому от полного захвата машины
это не защищает — защищает от утечки самих копий. Забытый пароль означает потерянные копии:
храните его отдельно от машины.
"""

import logging
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path

from app.config import ROOT_DIR, Settings

log = logging.getLogger(__name__)

PREFIX = "app-"
SUFFIX = ".db"
ENCRYPTED_SUFFIX = ".enc"
# sqlite+aiosqlite:///./data/app.db → ./data/app.db
SQLITE_URL_PREFIX = "sqlite+aiosqlite:///"

# Заголовок зашифрованного файла: по нему узнаём свой формат и не путаем его с открытой базой
MAGIC = b"BANYA1"
SALT_LEN = 16
NONCE_LEN = 12
# 200 000 итераций PBKDF2: перебор пароля с видеокарты становится дорогим, а расшифровка
# одной копии на нашей машине занимает доли секунды
KDF_ITERATIONS = 200_000


def db_path(settings: Settings) -> Path | None:
    """Файл базы из DATABASE_URL. Для не-SQLite (Postgres) — None: там копия делается средствами СУБД.

    Относительный путь считается от папки проекта, а не от текущего каталога: приложение
    могут запустить и из другого места, а база должна найтись та же самая.
    """
    url = settings.DATABASE_URL
    if not url.startswith(SQLITE_URL_PREFIX):
        return None
    raw = url[len(SQLITE_URL_PREFIX):]
    path = Path(raw)
    return path if path.is_absolute() else (ROOT_DIR / path).resolve()


def copies(directory: Path) -> list[Path]:
    """Копии в папке, от старых к свежим. Имена: app-2026-12-14_101530.db (или ...db.enc)."""
    if not directory.is_dir():
        return []
    found = set(directory.glob(f"{PREFIX}*{SUFFIX}")) | set(directory.glob(f"{PREFIX}*{SUFFIX}{ENCRYPTED_SUFFIX}"))
    return sorted(found)


def destinations(settings: Settings) -> list[Path]:
    """Куда класть копию: основное место и, если задано, второе (другой диск)."""
    places = [settings.backup_dir]
    second = settings.backup_dir_2
    if second is not None and second != settings.backup_dir:
        places.append(second)
    return places


def make(settings: Settings, *, now: datetime | None = None, force: bool = False) -> Path | None:
    """Делает копию базы во все места. Возвращает путь к копии или None, если копия не нужна.

    force=True — копировать, даже если свежая копия только что сделана (ручной запуск).
    """
    source = db_path(settings)
    if source is None:
        log.info("Резервная копия: база не SQLite, копию делает сама СУБД")
        return None
    if not source.is_file():
        log.warning("Резервная копия: базы нет по пути %s", source)
        return None

    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    password = settings.BACKUP_PASSWORD.strip()
    written: list[Path] = []
    for directory in destinations(settings):
        latest = copies(directory)
        if latest and not force and _age_hours(latest[-1], now) < settings.BACKUP_MIN_AGE_HOURS:
            continue  # свежая копия уже есть: частые перезапуски не должны плодить файлы
        directory.mkdir(parents=True, exist_ok=True)
        name = f"{PREFIX}{stamp}{SUFFIX}{ENCRYPTED_SUFFIX if password else ''}"
        target = directory / name
        try:
            _write_copy(source, target, password)
        except (sqlite3.Error, OSError, ValueError) as exc:
            log.error("Резервная копия в %s не сделана: %s", directory, exc)
            target.unlink(missing_ok=True)
            continue
        prune(directory, settings.BACKUP_KEEP)
        written.append(target)

    if not written:
        return None
    log.info("Резервная копия базы: %s", ", ".join(str(path) for path in written))
    return written[0]


def _write_copy(source: Path, target: Path, password: str) -> None:
    """Без пароля — сразу на место. С паролем — сначала во временный файл, чтобы открытая
    копия не осталась на диске ни на секунду."""
    if not password:
        _copy(source, target)
        return
    temporary = target.with_name(target.name + ".part")
    try:
        _copy(source, temporary)
        target.write_bytes(encrypt(temporary.read_bytes(), password))
    finally:
        temporary.unlink(missing_ok=True)


def _copy(source: Path, target: Path) -> None:
    """Согласованная копия средствами SQLite."""
    src = sqlite3.connect(source)
    try:
        dest = sqlite3.connect(target)
        try:
            src.backup(dest)
        finally:
            dest.close()
    finally:
        src.close()


def _age_hours(path: Path, now: datetime | None = None) -> float:
    """Возраст копии в часах — по имени файла, а не по времени изменения: время изменения
    сбивается при копировании папки на другой диск. Время местное: в имени копии владелец
    видит те же часы, что в проводнике."""
    name = path.name
    if name.endswith(ENCRYPTED_SUFFIX):
        name = name[: -len(ENCRYPTED_SUFFIX)]
    try:
        made = datetime.strptime(name[len(PREFIX): -len(SUFFIX)], "%Y-%m-%d_%H%M%S")
    except ValueError:
        return float("inf")  # имя не разобрали — считаем копию старой и делаем новую
    return ((now or datetime.now()) - made).total_seconds() / 3600


def prune(directory: Path, keep: int) -> int:
    """Оставляет keep последних копий, лишние удаляет. Возвращает, сколько удалил."""
    if keep < 1:
        return 0
    removed = 0
    for old in copies(directory)[:-keep]:
        old.unlink(missing_ok=True)
        removed += 1
    return removed


def is_encrypted(blob: bytes) -> bool:
    """Наш зашифрованный файл узнаём по заголовку."""
    return blob.startswith(MAGIC)


def encrypt(data: bytes, password: str) -> bytes:
    """Шифрует копию паролем: BANYA1 + соль + nonce + шифртекст с меткой целостности.

    Ключ считаем из пароля через PBKDF2 (медленно — так и задумано: перебор пароля дорог),
    шифруем AES-256-GCM: он же проверяет, что файл не подменили и не испортили.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    salt = secrets.token_bytes(SALT_LEN)
    nonce = secrets.token_bytes(NONCE_LEN)
    key = PBKDF2HMAC(algorithm=SHA256(), length=32, salt=salt, iterations=KDF_ITERATIONS).derive(
        password.encode("utf-8"))
    return MAGIC + salt + nonce + AESGCM(key).encrypt(nonce, data, None)


def decrypt(blob: bytes, password: str) -> bytes:
    """Расшифровывает копию. Не подошёл пароль или файл испорчен — ValueError с понятным текстом."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    if not is_encrypted(blob):
        raise ValueError("файл не зашифрован: это обычная копия базы")
    salt = blob[len(MAGIC):len(MAGIC) + SALT_LEN]
    nonce = blob[len(MAGIC) + SALT_LEN:len(MAGIC) + SALT_LEN + NONCE_LEN]
    body = blob[len(MAGIC) + SALT_LEN + NONCE_LEN:]
    key = PBKDF2HMAC(algorithm=SHA256(), length=32, salt=salt, iterations=KDF_ITERATIONS).derive(
        password.encode("utf-8"))
    try:
        return AESGCM(key).decrypt(nonce, body, None)
    except InvalidTag as exc:
        raise ValueError("не подошёл пароль или копия повреждена") from exc


def read(path: Path, password: str = "") -> bytes:
    """Содержимое копии: зашифрованную расшифровываем, открытую отдаём как есть."""
    blob = path.read_bytes()
    if not is_encrypted(blob):
        return blob
    if not password.strip():
        raise ValueError("копия зашифрована, а BACKUP_PASSWORD не задан")
    return decrypt(blob, password)


def restore(source: Path, target: Path, password: str = "") -> Path:
    """Разворачивает копию в файл базы. Возвращает путь, куда записали."""
    if not source.is_file():
        raise ValueError(f"копии нет: {source}")
    if target.exists():
        raise ValueError(f"файл уже есть, не перезаписываю: {target}")
    data = read(source, password)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target
