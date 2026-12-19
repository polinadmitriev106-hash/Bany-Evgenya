"""Копии базы заявок: сделать сейчас, посмотреть, развернуть обратно.

Обычно копия делается сама: при запуске приложения и дальше раз в сутки (см. app/__main__.py).
Этот запуск нужен перед рискованным делом — правкой базы, чисткой заявок, переносом на другой
компьютер, — и чтобы проверить, что копии вообще разворачиваются.

Запуск из корня проекта:
    python tools/backup_db.py                 # сделать копию сейчас
    python tools/backup_db.py --list          # какие копии есть и что в них
    python tools/backup_db.py --restore data/vosstanovit.db
    python tools/backup_db.py --list --dir D:/BanyaBackups   # посмотреть второе место

Разворот копии: --restore берёт самую свежую копию и раскладывает её в указанный файл.
Существующий файл не перезаписывается: чтобы развернуть копию поверх рабочей базы, её сначала
надо переименовать руками — так ошибиться и потерять данные труднее.
"""

import argparse
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.services import backup  # noqa: E402


def leads_in(data: bytes) -> int:
    """Сколько заявок в копии — сразу видно, что файл целый, а не пустышка."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.deserialize(data)
        return conn.execute("select count(*) from leads").fetchone()[0]
    except sqlite3.Error as exc:
        raise ValueError(f"не читается как база ({exc})") from exc
    finally:
        conn.close()


def describe(path: pathlib.Path, password: str) -> str:
    size = path.stat().st_size // 1024
    if backup.is_encrypted(path.read_bytes()):
        if not password.strip():
            return f"зашифрована, {size} КБ — для просмотра нужен пароль BACKUP_PASSWORD"
        try:
            return f"зашифрована, заявок: {leads_in(backup.read(path, password))}, {size} КБ"
        except ValueError as exc:
            return f"зашифрована, {size} КБ — {exc}"
    try:
        return f"заявок: {leads_in(path.read_bytes())}, {size} КБ"
    except ValueError as exc:
        return f"{size} КБ — {exc}"


def newest(settings) -> pathlib.Path | None:
    """Самая свежая копия из всех мест: сначала основное, потом второе."""
    for directory in backup.destinations(settings):
        found = backup.copies(directory)
        if found:
            return found[-1]
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Копии базы заявок")
    ap.add_argument("--list", action="store_true", help="показать копии и выйти")
    ap.add_argument("--restore", metavar="ФАЙЛ", help="развернуть самую свежую копию в этот файл")
    ap.add_argument("--from", dest="source", metavar="КОПИЯ", help="развернуть именно эту копию")
    ap.add_argument("--dir", dest="folder", metavar="ПАПКА", help="смотреть копии в другой папке")
    args = ap.parse_args()

    settings = get_settings()
    password = settings.BACKUP_PASSWORD
    places = [pathlib.Path(args.folder)] if args.folder else backup.destinations(settings)

    if args.restore:
        source = pathlib.Path(args.source) if args.source else newest(settings)
        if source is None:
            print("копий нет — сначала сделайте: python tools/backup_db.py")
            return 1
        target = pathlib.Path(args.restore)
        try:
            full = backup.restore(source, target, password)
        except ValueError as exc:
            print(f"не развернулось: {exc}")
            return 1
        data = full.read_bytes()
        print(f"развернул {source.name} → {full}")
        print(f"заявок в развёрнутой базе: {leads_in(data)}")
        print("Проверьте её отдельно и держите под другим именем: рабочая база не тронута.")
        return 0

    print("папки с копиями:")
    for directory in places:
        print(f"  {directory}{'' if directory.is_dir() else '  (нет такой папки)'}")

    if args.list:
        empty = True
        for directory in places:
            found = backup.copies(directory)
            if not found:
                continue
            empty = False
            print(f"\n{directory}:")
            for path in found[-10:]:
                print(f"  {path.name} — {describe(path, password)}")
        if empty:
            print("копий нет")
            return 1
        return 0

    made = backup.make(settings, force=True)
    if made is None:
        print("копия не сделана: базы нет или база не SQLite")
        return 1
    print(f"\nготова: {made}")
    print(f"в ней — {describe(made, password)}")
    if len(backup.destinations(settings)) == 1:
        print("Второе место копий не задано (BACKUP_DIR_2): копия лежит на том же диске, что и база.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
