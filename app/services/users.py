"""Пользователи: найти или создать."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import User
from app.services import billing
from app.timeutil import utcnow


async def get_by_tg(session: AsyncSession, tg_id: int) -> User | None:
    return await session.scalar(select(User).where(User.tg_id == tg_id))


async def get_or_create(session: AsyncSession, tg_id: int, username: str | None,
                        first_name: str | None, settings: Settings) -> tuple[User, bool]:
    """Возвращает (пользователь, создан_ли_сейчас). Новичку начисляются бесплатные ролики."""
    user = await get_by_tg(session, tg_id)
    if user is not None:
        user.last_seen_at = utcnow()
        await session.commit()
        return user, False
    user = User(tg_id=tg_id, username=username, first_name=first_name, free_left=0, credits=0)
    session.add(user)
    await session.flush()
    await billing.grant_welcome(session, user, settings)
    await session.commit()
    return user, True
