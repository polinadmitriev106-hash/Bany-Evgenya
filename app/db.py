"""Подключение к базе данных (SQLite по умолчанию, PostgreSQL через DATABASE_URL)."""

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


engine: AsyncEngine | None = None
session_factory: async_sessionmaker[AsyncSession] | None = None


def setup(database_url: str) -> async_sessionmaker[AsyncSession]:
    """Создаёт движок и фабрику сессий. Вызывается один раз при старте."""
    global engine, session_factory
    kwargs: dict = {}
    if database_url.startswith("sqlite"):
        if ":memory:" in database_url:
            # для тестов: одна общая память на весь процесс
            kwargs = {"poolclass": StaticPool, "connect_args": {"check_same_thread": False}}
        else:
            # создаём папку data/, если её ещё нет
            db_path = database_url.split("///", 1)[-1]
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(database_url, **kwargs)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return session_factory


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if session_factory is None:
        raise RuntimeError("База не настроена: вызовите app.db.setup()")
    return session_factory


async def init_db() -> None:
    """Создаёт таблицы, если их ещё нет (миграции Alembic в ROADMAP)."""
    from app import models  # noqa: F401  регистрируем модели

    assert engine is not None
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def dispose() -> None:
    if engine is not None:
        await engine.dispose()
