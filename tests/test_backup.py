"""Резервные копии базы заявок: копия делается сама, не плодит файлы и не растёт без предела."""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.config import Settings
from app.services import backup


def filled_db(path: Path, leads: int = 2) -> None:
    """База с заявками: у SQLite в файле, чтобы копировать было что."""
    conn = sqlite3.connect(path)
    conn.execute("create table leads (id integer primary key, phone text)")
    conn.executemany("insert into leads (phone) values (?)", [(f"+790000000{i:02d}",) for i in range(leads)])
    conn.commit()
    conn.close()


def db_settings(tmp_path, **overrides) -> Settings:
    db = tmp_path / "app.db"
    if not db.exists():
        filled_db(db)
    values = {"DATABASE_URL": f"sqlite+aiosqlite:///{db}", "BACKUP_DIR": tmp_path / "backups",
              "BACKUP_KEEP": 3, "BACKUP_MIN_AGE_HOURS": 20}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def leads_in(path: Path) -> int:
    """Сколько заявок в копии: так видно, что файл целый, а не пустышка."""
    conn = sqlite3.connect(path)
    try:
        return conn.execute("select count(*) from leads").fetchone()[0]
    finally:
        conn.close()


def test_copy_keeps_leads(tmp_path):
    settings = db_settings(tmp_path)
    made = backup.make(settings, force=True)
    assert made is not None and made.is_file()
    assert leads_in(made) == 2
    assert made.parent == settings.backup_dir  # копии лежат вне папки проекта


def test_fresh_copy_is_not_duplicated(tmp_path):
    """Перезапуск приложения копий не плодит: свежая копия уже есть."""
    settings = db_settings(tmp_path)
    backup.make(settings, force=True)
    assert backup.make(settings) is None
    assert len(backup.copies(settings.backup_dir)) == 1


def test_copy_appears_again_next_day(tmp_path):
    settings = db_settings(tmp_path)
    start = datetime(2026, 12, 1, 9, 0, 0)
    first = backup.make(settings, now=start, force=True)
    second = backup.make(settings, now=start + timedelta(hours=21))
    assert second is not None and second != first
    assert len(backup.copies(settings.backup_dir)) == 2


def test_keeps_only_last_copies(tmp_path):
    """Папка не растёт без предела: остаются последние BACKUP_KEEP копий."""
    settings = db_settings(tmp_path)
    start = datetime(2026, 12, 1, 9, 0, 0)
    for day in range(5):
        backup.make(settings, now=start + timedelta(days=day))
    left = backup.copies(settings.backup_dir)
    assert len(left) == 3
    assert left[-1].stem == f"app-{(start + timedelta(days=4)).strftime('%Y-%m-%d_%H%M%S')}"


def test_no_database_no_copy(tmp_path):
    settings = db_settings(tmp_path)
    (tmp_path / "app.db").unlink()
    assert backup.make(settings, force=True) is None


def test_postgres_copy_is_left_to_the_database(tmp_path):
    """Не SQLite: копию снимает сама СУБД, приложение в это не лезет."""
    settings = db_settings(tmp_path, DATABASE_URL="postgresql+asyncpg://app:app@db:5432/app")
    assert backup.make(settings, force=True) is None


def test_backup_dir_expands_home(tmp_path):
    """«~» в настройке должен стать домашней папкой, иначе копии лягут в папку с именем «~»."""
    settings = db_settings(tmp_path, BACKUP_DIR="~/BanyaBackups")
    assert settings.backup_dir == Path.home() / "BanyaBackups"
    assert "~" not in str(settings.backup_dir)


def leads_in_bytes(data: bytes) -> int:
    """Заявки прямо из содержимого копии: не надо распаковывать её в файл."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.deserialize(data)
        return conn.execute("select count(*) from leads").fetchone()[0]
    finally:
        conn.close()


def test_second_destination_gets_the_same_copy(tmp_path):
    """Второе место — другой диск: без него копия умирает вместе с базой."""
    settings = db_settings(tmp_path, BACKUP_DIR_2=str(tmp_path / "second"))
    made = backup.make(settings, force=True)
    second = backup.copies(tmp_path / "second")
    assert len(second) == 1 and second[0].name == made.name
    assert leads_in(second[0]) == 2


def test_each_place_rotates_its_own_copies(tmp_path):
    settings = db_settings(tmp_path, BACKUP_DIR_2=str(tmp_path / "second"), BACKUP_KEEP=2)
    start = datetime(2026, 12, 1, 9, 0, 0)
    for day in range(3):
        backup.make(settings, now=start + timedelta(days=day))
    assert len(backup.copies(settings.backup_dir)) == 2
    assert len(backup.copies(tmp_path / "second")) == 2


def test_encrypted_copy_leaves_no_open_file(tmp_path):
    """С паролем на диске не должно остаться открытой копии: иначе шифрование бессмысленно."""
    settings = db_settings(tmp_path, BACKUP_PASSWORD="тайный-пароль")
    made = backup.make(settings, force=True)
    assert made.name.endswith(".db.enc") and backup.is_encrypted(made.read_bytes())
    assert backup.copies(settings.backup_dir) == [made]  # открытых рядом нет
    assert leads_in_bytes(backup.read(made, "тайный-пароль")) == 2


def test_wrong_password_does_not_open_the_copy(tmp_path):
    settings = db_settings(tmp_path, BACKUP_PASSWORD="правильный")
    made = backup.make(settings, force=True)
    with pytest.raises(ValueError, match="не подошёл пароль"):
        backup.read(made, "неправильный")
    with pytest.raises(ValueError, match="BACKUP_PASSWORD не задан"):
        backup.read(made, "")


def test_damaged_copy_is_not_accepted(tmp_path):
    """AES-GCM замечает подмену: испорченный файл не выдаётся за рабочий."""
    settings = db_settings(tmp_path, BACKUP_PASSWORD="пароль")
    made = backup.make(settings, force=True)
    blob = bytearray(made.read_bytes())
    blob[-1] ^= 0x01
    with pytest.raises(ValueError, match="повреждена"):
        backup.decrypt(bytes(blob), "пароль")


def test_restore_unpacks_the_copy(tmp_path):
    settings = db_settings(tmp_path)
    made = backup.make(settings, force=True)
    target = tmp_path / "vosstanovlennaya.db"
    assert backup.restore(made, target) == target
    assert leads_in(target) == 2


def test_restore_unpacks_encrypted_copy(tmp_path):
    settings = db_settings(tmp_path, BACKUP_PASSWORD="пароль")
    made = backup.make(settings, force=True)
    backup.restore(made, tmp_path / "vosstanovlennaya.db", "пароль")
    assert leads_in(tmp_path / "vosstanovlennaya.db") == 2


def test_restore_does_not_overwrite_existing_file(tmp_path):
    """Развернуть копию поверх рабочей базы можно только руками: так потерять данные труднее."""
    settings = db_settings(tmp_path)
    made = backup.make(settings, force=True)
    target = tmp_path / "app.db"  # рабочая база уже существует
    with pytest.raises(ValueError, match="не перезаписываю"):
        backup.restore(made, target)
