import json
import uuid

import httpx
import httpx2
import pytest
import respx

from app.llm import gigachat as gc
from app.llm.anthropic_provider import AnthropicLLM
from app.llm.base import LLMError
from app.llm.mock import MockLLM
from app.llm.openai_compat import OpenAICompatLLM
from app.llm.registry import get_llm

CHAT_OK = {"choices": [{"message": {"content": "Привет!"}}]}


class Clock:
    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        return self.t


def oauth_response(expires_ms: int, token: str = "tok-1"):
    return httpx.Response(200, json={"access_token": token, "expires_at": expires_ms})


@respx.mock
async def test_gigachat_oauth_and_cache():
    clock = Clock(1_000.0)
    oauth = respx.post(gc.OAUTH_URL).mock(return_value=oauth_response(int((1_000 + 1800) * 1000)))
    chat = respx.post(gc.CHAT_URL).mock(return_value=httpx.Response(200, json=CHAT_OK))
    llm = gc.GigaChatLLM("QkFTRTY0S0VZ", "GIGACHAT_API_PERS", "GigaChat", clock=clock)
    assert await llm.complete("sys", "hi") == "Привет!"
    assert await llm.complete("sys", "hi again") == "Привет!"
    assert oauth.call_count == 1  # токен закэширован
    req = oauth.calls[0].request
    assert req.headers["Authorization"] == "Basic QkFTRTY0S0VZ"
    assert uuid.UUID(req.headers["RqUID"]).version == 4
    assert req.content == b"scope=GIGACHAT_API_PERS"
    assert chat.calls[0].request.headers["Authorization"] == "Bearer tok-1"
    payload = json.loads(chat.calls[0].request.content)
    assert payload["model"] == "GigaChat" and payload["messages"][0]["role"] == "system"
    # время почти вышло (меньше 60 сек до конца): токен обновляется
    clock.t = 1_000 + 1800 - 30
    oauth.mock(return_value=oauth_response(int((clock.t + 1800) * 1000), "tok-2"))
    await llm.complete("sys", "hi")
    assert oauth.call_count == 2
    assert chat.calls[-1].request.headers["Authorization"] == "Bearer tok-2"


@pytest.mark.parametrize("flag", [True, False])
async def test_gigachat_verify_flag(monkeypatch, settings, flag):
    seen = []
    real = httpx.AsyncClient

    def spy(*args, **kwargs):
        seen.append(kwargs.get("verify", True))
        return real(*args, **kwargs)

    monkeypatch.setattr(gc.httpx, "AsyncClient", spy)
    settings.LLM_PROVIDER, settings.GIGACHAT_AUTH_KEY, settings.GIGACHAT_VERIFY_SSL = "gigachat", "key", flag
    llm = get_llm(settings)
    with respx.mock:
        respx.post(gc.OAUTH_URL).mock(return_value=oauth_response(99_999_999_999_999))
        respx.post(gc.CHAT_URL).mock(return_value=httpx.Response(200, json=CHAT_OK))
        await llm.complete("s", "u")
    assert seen and all(v is flag for v in seen)


@respx.mock
async def test_openai_compat():
    route = respx.post("https://openrouter.ai/api/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=CHAT_OK))
    llm = OpenAICompatLLM("https://openrouter.ai/api/v1/", "sk-or-key", "free/model")
    assert await llm.complete("system!", "user?", 100) == "Привет!"
    req = route.calls[0].request
    assert req.headers["Authorization"] == "Bearer sk-or-key"
    body = json.loads(req.content)
    assert body["model"] == "free/model" and body["max_tokens"] == 100
    assert body["messages"] == [{"role": "system", "content": "system!"}, {"role": "user", "content": "user?"}]


@respx.mock
async def test_openai_compat_error():
    respx.post("https://x.test/v1/chat/completions").mock(return_value=httpx.Response(500))
    with pytest.raises(LLMError):
        await OpenAICompatLLM("https://x.test/v1", "k", "m").complete("s", "u")


async def test_anthropic_request_format():
    """SDK anthropic работает на httpx2, поэтому вместо respx подставляем MockTransport."""
    captured = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured.append(request)
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-4-5",
            "content": [{"type": "text", "text": "Готово"}], "stop_reason": "end_turn",
            "usage": {"input_tokens": 3, "output_tokens": 2},
        })

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    llm = AnthropicLLM("sk-ant-test", "claude-haiku-4-5", http_client=client)
    assert await llm.complete("системный", "вопрос", 50) == "Готово"
    req = captured[0]
    assert str(req.url) == "https://api.anthropic.com/v1/messages"
    auth = req.headers.get("x-api-key") or req.headers.get("authorization", "")
    assert "sk-ant-test" in auth
    body = json.loads(req.content)
    assert body["model"] == "claude-haiku-4-5" and body["system"] == "системный"
    assert body["messages"] == [{"role": "user", "content": "вопрос"}]


def test_anthropic_base_url_is_explicit():
    """Адрес передаётся явно, а не берётся из окружения машины.

    Иначе ANTHROPIC_BASE_URL со своего компьютера (свой шлюз) молча уводил бы туда запросы,
    хотя в .env указан обычный ключ Anthropic. Так и падал test_anthropic_request_format.
    """
    gateway = AnthropicLLM("sk-ant-test", "claude-haiku-4-5", base_url="https://gw.test/ai")
    assert str(gateway.client.base_url).rstrip("/") == "https://gw.test/ai"
    default = AnthropicLLM("sk-ant-test", "claude-haiku-4-5")
    assert str(default.client.base_url).startswith("https://api.anthropic.com")


@pytest.mark.parametrize("name", ["anthropic", "gigachat", "openai_compat", "mock", "unknown"])
def test_registry_without_keys_gives_mock(settings, name):
    settings.LLM_PROVIDER = name
    assert isinstance(get_llm(settings), MockLLM)
