"""ИИ-редактор: по описанию фото пишет подпись на видео, пост и хэштеги."""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field

from app.ai import prompts
from app.llm.base import LLMProvider

log = logging.getLogger(__name__)
TITLE_MAX = 40


@dataclass
class Caption:
    title: str
    post: str
    hashtags: list[str] = field(default_factory=list)

    def full_post(self) -> str:
        """Текст поста целиком: удобно скопировать одним сообщением."""
        return (self.post + "\n\n" + " ".join(self.hashtags)).strip()


def normalize_hashtags(tags) -> list[str]:
    """Хэштеги: с #, без пробелов и знаков, без дублей, не больше 8."""
    if isinstance(tags, str):
        tags = re.split(r"[\s,]+", tags)
    result: list[str] = []
    seen: set[str] = set()
    for tag in tags or []:
        clean = re.sub(r"[^\w]", "", str(tag), flags=re.UNICODE)
        if not clean:
            continue
        tag_norm = "#" + clean
        if tag_norm.lower() not in seen:
            seen.add(tag_norm.lower())
            result.append(tag_norm)
    return result[:8]


def cut_title(title: str) -> str:
    title = " ".join(str(title).split())
    if len(title) <= TITLE_MAX:
        return title
    return title[: TITLE_MAX - 1].rstrip() + "…"


def parse_caption(text: str) -> Caption | None:
    """Достаёт JSON из ответа модели (в том числе из блока ```json). Битый ответ: None."""
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S) or re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(1) if match.re.groups else match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not data.get("title"):
        return None
    return Caption(cut_title(data["title"]), str(data.get("post") or "").strip(),
                   normalize_hashtags(data.get("hashtags")))


def fallback_caption(description: str) -> Caption:
    """Запасной вариант, если ИИ недоступен или ответил непонятно."""
    title = cut_title(description.strip().capitalize() or "Наша новая работа")
    post = f"{title}. Показываем результат нашей работы. Пишите, ответим на вопросы!"
    return Caption(title, post, ["#баня", "#отделкабани", "#нашиработы", "#ремонт", "#интерьер"])


async def generate_caption(llm: LLMProvider, description: str, variant: int = 1, timeout: float = 30) -> Caption:
    user = description.strip()[:500]
    if variant > 1:
        user += "\n" + prompts.EDITOR_VARIANT_HINT.format(n=variant)
    try:
        # 1200: часть лимита уходит на размышления «думающих» моделей (Gemini 3.x)
        raw = await asyncio.wait_for(llm.complete(prompts.EDITOR_SYSTEM, user, 1200), timeout=timeout)
    except Exception as exc:  # любая ошибка ИИ не должна ломать сценарий
        log.warning("ИИ-редактор недоступен: %s", type(exc).__name__)
        return fallback_caption(description)
    return parse_caption(raw) or fallback_caption(description)
