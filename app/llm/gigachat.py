"""GigaChat от Сбера. Сначала получаем OAuth-токен по ключу авторизации (живёт 30 минут),
кэшируем его и обновляем за минуту до истечения."""

import asyncio
import time
import uuid

import httpx

from app.llm.base import LLMError

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"


class GigaChatTokenCache:
    def __init__(self, auth_key: str, scope: str, verify: bool = True, timeout: float = 30, clock=time.time):
        self.auth_key = auth_key
        self.scope = scope
        self.verify = verify
        self.timeout = timeout
        self._clock = clock
        self._token: str | None = None
        self._expires_at = 0.0  # секунды
        self._lock = asyncio.Lock()  # чтобы два запроса не обновляли токен одновременно

    async def get(self, force: bool = False) -> str:
        async with self._lock:
            if not force and self._token and self._clock() < self._expires_at - 60:
                return self._token
            headers = {
                "Authorization": f"Basic {self.auth_key}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            }
            async with httpx.AsyncClient(verify=self.verify, timeout=self.timeout) as client:
                resp = await client.post(OAUTH_URL, headers=headers, data={"scope": self.scope})
            resp.raise_for_status()
            data = resp.json()
            self._token = data["access_token"]
            self._expires_at = data["expires_at"] / 1000  # в ответе миллисекунды
            return self._token


class GigaChatLLM:
    name = "gigachat"

    def __init__(self, auth_key: str, scope: str, model: str, verify: bool = True, timeout: float = 30,
                 clock=time.time):
        self.model = model
        self.verify = verify  # False только при GIGACHAT_VERIFY_SSL=false
        self.timeout = timeout
        self.tokens = GigaChatTokenCache(auth_key, scope, verify, timeout, clock)

    async def _ask(self, token: str, payload: dict) -> httpx.Response:
        async with httpx.AsyncClient(verify=self.verify, timeout=self.timeout) as client:
            return await client.post(CHAT_URL, json=payload, headers={"Authorization": f"Bearer {token}"})

    async def complete(self, system: str, user: str, max_tokens: int = 600) -> str:
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        try:
            resp = await self._ask(await self.tokens.get(), payload)
            if resp.status_code == 401:  # токен протух раньше срока: обновляем один раз
                resp = await self._ask(await self.tokens.get(force=True), payload)
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError(f"gigachat: {type(exc).__name__}") from exc
        if not text:
            raise LLMError("gigachat: пустой ответ")
        return text.strip()
