"""Время в UTC без часового пояса: так одинаково работает и SQLite, и PostgreSQL."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)
