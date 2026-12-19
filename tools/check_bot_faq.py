"""Прогоняет вопросы из чек-листа через FAQ бота и показывает, на что он не отвечает.

Сейчас бот отвечает без ИИ (`LLM_PROVIDER=mock`), то есть текстом из `app/ai/assistant.py`.
Скрипт берёт вопросы прямо из документа `docs/Вопросы боту (проверка ответов).md`
(разделы 1-4), поэтому список вопросов ведётся в одном месте.

Запуск из корня проекта:
    python tools/check_bot_faq.py
    python tools/check_bot_faq.py --verbose

Ответ «НЕТ ОТВЕТА» — это не ошибка в документах, а пробел FAQ: клиенту уходит общий текст
«Я помогаю по внутренней отделке бань…». После правок FAQ прогонять заново.
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ai import assistant  # noqa: E402  (путь к проекту добавляется выше)

DOC = ROOT / "docs" / "Вопросы боту (проверка ответов).md"
QUESTION = re.compile(r"^\*\*(\d+)\.\*\*\s+`(.+?)`\s*$")
LAST_SECTION = "## 5."  # дальше идут команды бота: они не ходят через FAQ


def questions_from_doc() -> list[tuple[int, str]]:
    """[(номер, вопрос)] из разделов 1-4 документа. Нет файла — пусто."""
    if not DOC.is_file():
        return []
    found = []
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if line.startswith(LAST_SECTION):
            break
        match = QUESTION.match(line.strip())
        if match:
            found.append((int(match.group(1)), match.group(2)))
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description="Проверка ответов FAQ на вопросы чек-листа")
    ap.add_argument("--verbose", action="store_true", help="показать, чем ответил каждый вопрос")
    ap.add_argument("--full", action="store_true", help="показать ответы целиком")
    args = ap.parse_args()

    questions = questions_from_doc()
    if not questions:
        print(f"не нашёл вопросов в {DOC}")
        return 1

    silent, answered = [], []
    for number, question in questions:
        reply = assistant.faq_answer(question)
        if reply == assistant.DEFAULT_ANSWER:
            silent.append((number, question))
            if args.verbose:
                print(f"{number:02d} НЕТ ОТВЕТА  {question}")
        else:
            answered.append((number, question, reply))
            if args.verbose:
                # начало ответа — чтобы глазами видеть, в какую тему ушёл вопрос
                signature = " ".join(reply.split())[:70]
                print(f"{number:02d} ответил     {question}")
                print(f"     -> {signature}…" if not args.full else f"     -> {reply}")

    print(f"\nвопросов в чек-листе: {len(questions)}")
    print(f"отвечает по документам: {len(answered)}")
    print(f"отвечает общим текстом: {len(silent)}")

    if silent:
        print("\nНЕТ ОТВЕТА (приходит «Я помогаю по внутренней отделке бань…»):")
        for number, question in silent:
            print(f"  {number:02d}. {question}")
        print("\nСмотрите по смыслу: про выдуманные цифры, отзывы, скидки и юридические советы")
        print("бот и должен молчать — там общий ответ правильный. Для остальных тем ответ")
        print("дописывается правилом в FAQ (app/ai/assistant.py) или включением ИИ.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
