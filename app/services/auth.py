"""Вход в личный кабинет по одноразовой ссылке из бота и подписанная cookie-сессия."""

import hashlib
import secrets
from datetime import timedelta

from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LoginToken
from app.timeutil import utcnow

TOKEN_TTL = timedelta(minutes=15)
SESSION_COOKIE = "session"
ADMIN_COOKIE = "admin_session"
SESSION_MAX_AGE = 7 * 24 * 3600  # 7 дней
ADMIN_MAX_AGE = 24 * 3600


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_login_token(session: AsyncSession, user_id: int) -> str:
    """Создаёт токен для ссылки. В базе хранится только его SHA-256."""
    token = secrets.token_urlsafe(32)
    session.add(LoginToken(token_hash=hash_token(token), user_id=user_id, expires_at=utcnow() + TOKEN_TTL))
    await session.commit()
    return token


async def peek_login_token(session: AsyncSession, token: str) -> bool:
    """Проверяет токен, НЕ расходуя его (для страницы с кнопкой «Войти»)."""
    row = await session.get(LoginToken, hash_token(token))
    return row is not None and row.used_at is None and row.expires_at > utcnow()


async def consume_login_token(session: AsyncSession, token: str) -> int | None:
    """Гасит токен и возвращает user_id. Повторно, просрочено или неверно: None."""
    now = utcnow()
    result = await session.execute(
        update(LoginToken)
        .where(LoginToken.token_hash == hash_token(token), LoginToken.used_at.is_(None),
               LoginToken.expires_at > now)
        .values(used_at=now)
        .returning(LoginToken.user_id)
    )
    user_id = result.scalar_one_or_none()
    await session.commit()
    return user_id


def _serializer(secret_key: str, salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret_key, salt=salt)


def make_session(secret_key: str, user_id: int) -> str:
    return _serializer(secret_key, "session").dumps({"uid": user_id})


def read_session(secret_key: str, value: str | None) -> int | None:
    if not value:
        return None
    try:
        data = _serializer(secret_key, "session").loads(value, max_age=SESSION_MAX_AGE)
    except BadSignature:
        return None
    return data.get("uid") if isinstance(data, dict) else None


def make_admin_session(secret_key: str) -> str:
    return _serializer(secret_key, "admin").dumps({"admin": True})


def read_admin_session(secret_key: str, value: str | None) -> bool:
    if not value:
        return False
    try:
        data = _serializer(secret_key, "admin").loads(value, max_age=ADMIN_MAX_AGE)
    except BadSignature:
        return False
    return isinstance(data, dict) and data.get("admin") is True
