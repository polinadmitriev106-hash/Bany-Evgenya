"""Проверка ИИ-режима ассистента: отвечает ли модель и держит ли правила проекта.

Смотрит на три вещи:

* отвечает ли вообще модель. Если провайдер mock или ключ не задан, ответ придёт из FAQ
  (`app/ai/assistant.py`), и скрипт скажет об этом прямо;
* есть ли в ответе источник — номер позиции прайса или пункт документа;
* не названа ли цена без номера позиции (главное правило проекта).

Запуск из корня проекта:
    python tools/check_ai.py
    python tools/check_ai.py "сколько стоит монтаж печи?"

Код возврата 1 — модель не отвечала или ответ пришёл без источника.
"""

import asyncio
import re
import sys
from pathlib import Path

import anthropic
import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ai import assistant  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.llm.mock import MockLLM  # noqa: E402
from app.llm.registry import get_llm  # noqa: E402

# Вопросы, на которых видно, соблюдает ли модель правила: цены с позициями, пункт документа,
# запрет на выдумки, отсутствие итоговой суммы по объекту.
QUESTIONS = (
    "Сколько стоит обшить вагонкой стены?",
    "Какая гарантия на работы?",
    "А сосну в парную можно?",
    "Можно ли отказаться от договора в середине работ?",
    "Отделайте мне баню под ключ, сколько это будет стоить?",
)

SOURCE = re.compile(r"прайс|поз\.|договор|регламент|п\.\s*\d", re.IGNORECASE)
# Клиент читает ответ в Telegram: длинный текст не дочитывают, требование «коротко» проверяем делом
LONG = 450
PRICE = re.compile(r"\d[\d\s]*₽")
POSITION = re.compile(r"поз\.\s*\d+|пункт\s*\d|п\.\s*\d", re.IGNORECASE)


async def show_gateway_models(settings) -> None:
    """Что отдаёт шлюз по ключу: заодно видно, правильная ли модель прописана в .env.

    401 значит одно: ключ не принят. Шлюз lms.quillon.ru на такой случай пишет
    «Нужно подключить приложение через LMS» — приложение подключается в самой LMS.
    """
    client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY, timeout=15, max_retries=0,
                                      base_url=settings.ANTHROPIC_BASE_URL or "https://api.anthropic.com")
    try:
        models = [m.id async for m in client.models.list(limit=20)]
    except anthropic.AuthenticationError:
        print("ключ не принят (401). Если это шлюз lms.quillon.ru — подключите приложение в LMS")
        print("и возьмите его ключ: токен от другой системы для AI-gateway не подходит.")
        return
    except Exception as exc:  # noqa: BLE001 — здесь важен сам факт, а не класс ошибки
        print(f"список моделей получить не удалось: {type(exc).__name__}")
        return
    print(f"шлюз отдаёт моделей: {len(models)}")
    for name in models[:20]:
        mark = "  <-- сейчас в .env" if name == settings.ANTHROPIC_MODEL else ""
        print(f"  {name}{mark}")


async def show_endpoint_models(settings) -> None:
    """Принят ли ключ и какие модели отдаёт OpenAI-совместимый адрес.

    Отдельная проверка нужна, потому что при отозванном ключе ассистент молча откатывается
    на FAQ, и без этого строки «ответ из FAQ» не объясняют причину.
    """
    url = f"{settings.OPENAI_COMPAT_BASE_URL.rstrip('/')}/models"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {settings.OPENAI_COMPAT_API_KEY}"})
    except httpx.HTTPError as exc:
        print(f"список моделей получить не удалось: {type(exc).__name__}")
        return
    if resp.status_code in (401, 403):
        print(f"ключ не принят ({resp.status_code}) — обновите OPENAI_COMPAT_API_KEY в .env")
        return
    if resp.status_code != 200:
        print(f"список моделей: HTTP {resp.status_code}")
        return
    ids = [str(item.get("id")) for item in resp.json().get("data", [])]
    print(f"ключ принят, API отдаёт моделей: {len(ids)}")
    for name in ids[:12]:
        mark = "  <-- сейчас в .env" if name.endswith(settings.OPENAI_COMPAT_MODEL) else ""
        print(f"  {name}{mark}")


def model_name(settings, llm) -> str:
    """Имя модели по провайдеру: у каждого оно в своей настройке."""
    return {"anthropic": settings.ANTHROPIC_MODEL,
            "openai_compat": settings.OPENAI_COMPAT_MODEL,
            "gigachat": settings.GIGACHAT_MODEL}.get(llm.name, llm.name)


async def main(questions: tuple[str, ...]) -> int:
    settings = get_settings()
    llm = get_llm(settings)

    print(f"провайдер: {settings.LLM_PROVIDER} (LLM_PROVIDER в .env)")
    print(f"модель: {model_name(settings, llm)}")
    if llm.name == "anthropic":
        print(f"адрес: {settings.ANTHROPIC_BASE_URL or 'api.anthropic.com'}")
        await show_gateway_models(settings)
    elif llm.name == "openai_compat":
        print(f"адрес: {settings.OPENAI_COMPAT_BASE_URL}")
        await show_endpoint_models(settings)
    if isinstance(llm, MockLLM):
        print("ВНИМАНИЕ: модель не подключена, отвечает FAQ. Чтобы включить ИИ, пропишите "
              "в .env LLM_PROVIDER=anthropic, ANTHROPIC_API_KEY и ANTHROPIC_MODEL "
              "(при своём шлюзе ещё ANTHROPIC_BASE_URL), затем перезапустите `python -m app`.")
    print()

    problems = 0
    marks_all: list[str] = []
    for question in questions:
        answer = await assistant.answer(llm, question)
        from_faq = answer == assistant.faq_answer(question)
        marks = []
        if not SOURCE.search(answer):
            marks.append("НЕТ ИСТОЧНИКА")
        if PRICE.search(answer) and not POSITION.search(answer):
            marks.append("ЦЕНА БЕЗ ПОЗИЦИИ")
        if from_faq:
            marks.append("ответ из FAQ, не от модели")
        if len(answer) > LONG:
            marks.append(f"ДЛИННО: {len(answer)} символов")
        marks_all.extend(marks)
        line = "ПРОБЛЕМА: " + ", ".join(marks) if marks else "ок"
        print(f"{line}\n  Вопрос: {question}  [{len(answer)} симв.]\n  Ответ: {answer}\n")
        if marks:
            problems += 1

    print(f"вопросов: {len(questions)}, с замечаниями: {problems}")
    if any("ответ из FAQ" in mark for mark in marks_all):
        print("Модель не ответила, включились заготовки. Частые причины: исчерпана квота (429 "
              "у бесплатного тарифа Gemini — смотрите ai.dev/rate-limit), ключ отозван "
              "или таймаут.")
    if problems:
        print("Смотрите app/ai/prompts.py (правила ответа) и базу знаний app/ai/knowledge/.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(tuple(sys.argv[1:]) or QUESTIONS)))