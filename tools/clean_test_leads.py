"""Удаляет заявки, созданные при проверке работы формы.

Тестовые заявки помечены именами из списка TEST_NAMES — настоящие клиентские
заявки скрипт не трогает.

Запуск из корня проекта:
    python tools/clean_test_leads.py
"""

import sqlite3
import sys
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "data" / "app.db"
TEST_NAMES = ("Проверка формы", "Проверка уведомления")


def main() -> None:
    if not DB.is_file():
        sys.exit(f"базы нет: {DB}")
    conn = sqlite3.connect(DB)
    marks = ",".join("?" * len(TEST_NAMES))
    removed = conn.execute(f"delete from leads where name in ({marks})", TEST_NAMES).rowcount
    conn.commit()
    left = list(conn.execute("select id, name, notified from leads order by id"))
    print(f"удалено тестовых заявок: {removed}")
    print(f"осталось заявок: {len(left)}")
    for row in left:
        print("  ", row)


if __name__ == "__main__":
    main()