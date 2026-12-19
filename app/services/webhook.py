"""Исходящий вебхук (например, в n8n) о готовых роликах и оплатах. Без персональных данных."""

import hashlib
import hmac
import json
import logging

import httpx

from app.config import Settings
from app.timeutil import utcnow

log = logging.getLogger(__name__)


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def send_event(settings: Settings, name: str, payload: dict) -> bool:
    """Шлёт POST с JSON. Ошибка только пишется в лог и ничего не ломает."""
    if not settings.WEBHOOK_URL:
        return False
    data = {"event": name, **payload, "created_at": utcnow().isoformat() + "Z"}
    body = json.dumps(data, ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json"}
    if settings.WEBHOOK_SECRET:
        headers["X-Signature"] = sign(settings.WEBHOOK_SECRET, body)
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.post(settings.WEBHOOK_URL, content=body, headers=headers)
        resp.raise_for_status()
        return True
    except Exception as exc:
        log.warning("Вебхук %s не доставлен: %s", name, type(exc).__name__)
        return False
