"""База знаний ассистента: прайс, договор и регламент.

Файлы лежат в app/ai/knowledge/ и читаются один раз при первом вопросе.
Правите тексты там — код трогать не нужно.
"""

import logging
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"
# порядок важен: прайс и договор нужны чаще, чем регламент
FILES = ("price.md", "contract.md", "regulation.md")


@lru_cache(maxsize=1)
def load() -> str:
    """Склеенный текст базы знаний. Пустая строка, если файлов нет."""
    parts = []
    for name in FILES:
        path = KNOWLEDGE_DIR / name
        if not path.is_file():
            log.warning("База знаний: нет файла %s", path)
            continue
        parts.append(path.read_text(encoding="utf-8").strip())
    return "\n\n---\n\n".join(parts)


def available() -> bool:
    """Есть ли хоть один файл базы знаний."""
    return bool(load())


def clear_cache() -> None:
    """Сбросить кэш: нужно после правки файлов без перезапуска (используется в тестах)."""
    load.cache_clear()
