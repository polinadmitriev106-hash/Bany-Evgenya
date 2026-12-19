"""Провайдер mock: работает без сети и ключей, отвечает предсказуемо."""

import json


class MockLLM:
    name = "mock"

    async def complete(self, system: str, user: str, max_tokens: int = 600) -> str:
        if "JSON" in system:
            # режим ИИ-редактора: собираем подпись из слов описания
            words = [w.strip(".,!?") for w in user.split() if len(w) > 2]
            title = " ".join(words[:4]).capitalize() or "Наша новая работа"
            return json.dumps({
                "title": title,
                "post": f"{title}. Сделали аккуратно и с душой. Пишите, расскажем подробнее!",
                "hashtags": ["#баня", "#отделкабани", "#парилка", "#ремонт", "#своимируками"],
            }, ensure_ascii=False)
        return "Я пока работаю в простом режиме. Нажмите «🎬 Сделать ролик» или /help 🙂"
