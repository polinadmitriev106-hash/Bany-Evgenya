"""OpenAI-совместимые API: OpenRouter (есть бесплатные модели), DeepSeek и другие."""

import httpx

from app.llm.base import LLMError


class OpenAICompatLLM:
    name = "openai_compat"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 30,
                 reasoning: str = ""):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        # «Думающие» модели тратят max_tokens на размышления и не успевают ответить:
        # Gemini 3.x обрывался на середине мысли. reasoning_effort заказывает глубину.
        self.reasoning = reasoning

    async def complete(self, system: str, user: str, max_tokens: int = 600) -> str:
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if self.reasoning:
            payload["reasoning_effort"] = self.reasoning
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(f"{self.base_url}/chat/completions", json=payload,
                                         headers={"Authorization": f"Bearer {self.api_key}"})
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError(f"openai_compat: {type(exc).__name__}") from exc
        if not text:
            raise LLMError("openai_compat: пустой ответ")
        return text.strip()
