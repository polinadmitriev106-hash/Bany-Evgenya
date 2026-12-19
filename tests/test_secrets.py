"""Секреты живут только в `.env` — и больше нигде в проекте.

Проверка появилась после случая 10.12.2026: в отчёте `ПЕРЕНОС-ДИЗАЙНА.md` лежали
рабочие `BOT_TOKEN`, `SECRET_KEY`, `ADMIN_TOKEN` и ключи ИИ — те же, что в `.env`.
Документ при этом утверждал, что значения «заглушки», и в `.gitignore` его никто
не прятал. Правило проекта («секреты только в `.env`») держится этой проверкой.

Две независимые проверки:
  1. по форме ключа — ловит незнакомый ключ, даже если про него никто не помнит;
  2. по точному значению из `.env` — ловит ключ произвольной формы.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Куда не заглядываем: зависимости, кеши, база с заявками и сам файл секретов.
SKIP_DIRS = {".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache",
             "data", ".git", "node_modules", "evidence"}
SKIP_FILES = {".env"}
TEXT_SUFFIXES = {".py", ".md", ".txt", ".html", ".css", ".js", ".json", ".yml", ".yaml",
                 ".toml", ".cfg", ".ini", ".ps1", ".cmd", ".bat", ".sh", ".example", ".sample"}

# Формы ключей, которые не должны попадать в файлы проекта
SECRET_SHAPES = [
    (r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b", "токен Telegram-бота"),
    (r"sk-or-v1-[A-Za-z0-9]{32,}", "ключ OpenRouter"),
    (r"sk-ant-[A-Za-z0-9_-]{20,}", "ключ Anthropic"),
    (r"gsk_[A-Za-z0-9]{40,}", "ключ Groq"),
    (r"\bAQ\.[A-Za-z0-9_-]{30,}", "ключ Google AI"),
]


def project_files() -> list[Path]:
    """Текстовые файлы проекта, среди которых ищем секреты."""
    found = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.name in SKIP_FILES or path.name.startswith(".env.") and path.name != ".env.example":
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {".gitignore", ".env.example"}:
            continue
        found.append(path)
    return found


def env_values() -> dict[str, str]:
    """Значения секретов из `.env`. Нет файла — пусто (в чужом окружении это норма)."""
    path = ROOT / ".env"
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if key.endswith("_KEY") or key.endswith("_TOKEN") or key.endswith("_IDS"):
            # заглушки из шаблона и пустые значения не проверяем
            if len(value) >= 8 and not value.startswith("<"):
                values[key] = value
    return values


def test_files_are_scanned():
    """Страховка от «проверка есть, а файлов не нашла»."""
    files = project_files()
    assert len(files) > 30, f"просмотрено всего {len(files)} файлов — проверка сломана"
    assert any(f.name == "leads.py" for f in files)
    assert not any(".venv" in f.parts for f in files)


@pytest.mark.parametrize("pattern,title", SECRET_SHAPES)
def test_no_keys_by_shape(pattern, title):
    """Ни в одном файле проекта нет строки, похожей на рабочий ключ."""
    rx = re.compile(pattern)
    hits = []
    for path in project_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if rx.search(text):
            hits.append(str(path.relative_to(ROOT)))
    assert not hits, f"{title} найден в файлах: {hits}"


def test_no_keys_by_value():
    """Значения из `.env` не встречаются ни в одном файле проекта."""
    values = env_values()
    if not values:
        pytest.skip("нет .env — сравнивать не с чем")
    hits = []
    for path in project_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for key, value in values.items():
            if value in text:
                hits.append(f"{key} → {path.relative_to(ROOT)}")
    assert not hits, "секреты из .env найдены в файлах проекта: " + ", ".join(hits)


def test_gitignore_keeps_env_out():
    """`.env` не попадает в репозиторий, а шаблон `.env.example` — попадает."""
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    rules = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
    assert ".env" in rules
    assert ".env.*" in rules
    assert "!.env.example" in rules
    # порядок важен: исключение должно идти после правила, которое всё прячет
    assert rules.index("!.env.example") > rules.index(".env.*"), "шаблон .env.example останется скрытым"
