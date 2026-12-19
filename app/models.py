"""Таблицы базы данных (SQLAlchemy 2). Время везде в UTC."""

import enum
from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.timeutil import utcnow


def _enum(cls: type[enum.Enum]) -> Enum:
    # храним значения enum строками: одинаково работает в SQLite и Postgres
    return Enum(cls, native_enum=False, length=20, values_callable=lambda e: [x.value for x in e])


class JobStatus(enum.StrEnum):
    queued = "queued"
    processing = "processing"
    done = "done"
    failed = "failed"
    expired = "expired"


class Template(enum.StrEnum):
    banya_portfolio = "banya_portfolio"
    before_after = "before_after"
    simple = "simple"


class Aspect(enum.StrEnum):
    vertical = "9:16"
    square = "1:1"
    wide = "16:9"


class PaymentStatus(enum.StrEnum):
    pending = "pending"
    paid = "paid"


class TxReason(enum.StrEnum):
    welcome = "welcome"
    job = "job"
    refund = "refund"
    payment = "payment"
    admin_grant = "admin_grant"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str | None] = mapped_column(String(128))  # только для обращения в боте
    # баланс меняется только через app/services/billing.py (с записью в balance_tx)
    free_left: Mapped[int] = mapped_column(Integer, default=0)
    credits: Mapped[int] = mapped_column(Integer, default=0)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus), default=JobStatus.queued, index=True)
    template: Mapped[Template] = mapped_column(_enum(Template))
    aspect: Mapped[Aspect] = mapped_column(_enum(Aspect))
    provider: Mapped[str] = mapped_column(String(20), default="demo")
    caption_title: Mapped[str | None] = mapped_column(String(80))
    post_text: Mapped[str | None] = mapped_column(Text)
    photo_count: Mapped[int] = mapped_column(Integer, default=0)
    cost_free: Mapped[int] = mapped_column(Integer, default=0)
    cost_credits: Mapped[int] = mapped_column(Integer, default=0)
    refunded: Mapped[bool] = mapped_column(Boolean, default=False)
    watermark: Mapped[bool] = mapped_column(Boolean, default=False)
    result_path: Mapped[str | None] = mapped_column(String(500))
    result_size_bytes: Mapped[int | None] = mapped_column(Integer)
    tg_file_id: Mapped[str | None] = mapped_column(String(255))
    duration_sec: Mapped[float | None] = mapped_column(Float)
    external_ids: Mapped[list | None] = mapped_column(JSON)
    status_chat_id: Mapped[int | None] = mapped_column(BigInteger)
    status_message_id: Mapped[int | None] = mapped_column(BigInteger)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    user: Mapped[User] = relationship(lazy="joined")
    photos: Mapped[list["JobPhoto"]] = relationship(
        cascade="all, delete-orphan", order_by="JobPhoto.position", lazy="selectin"
    )


class JobPhoto(Base):
    __tablename__ = "job_photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    tg_file_id: Mapped[str | None] = mapped_column(String(255))  # откуда скачать фото
    path: Mapped[str | None] = mapped_column(String(500))  # обнуляется после удаления файла
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    package_code: Mapped[str] = mapped_column(String(20))
    credits: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)  # в копейках
    currency: Mapped[str] = mapped_column(String(3), default="RUB")
    status: Mapped[PaymentStatus] = mapped_column(_enum(PaymentStatus), default=PaymentStatus.pending)
    invoice_payload: Mapped[str] = mapped_column(String(64), unique=True)
    telegram_charge_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    provider_charge_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime)


class BalanceTx(Base):
    __tablename__ = "balance_tx"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    delta_free: Mapped[int] = mapped_column(Integer, default=0)
    delta_credits: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[TxReason] = mapped_column(_enum(TxReason))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id"))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))
    comment: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LoginToken(Base):
    __tablename__ = "login_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256, сам токен не храним
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)


class LeadStatus(enum.StrEnum):
    new = "new"
    contacted = "contacted"
    done = "done"
    spam = "spam"


class Lead(Base):
    """Заявка с сайта: имя и телефон, которые человек оставил в форме на /order."""

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str] = mapped_column(String(25))
    comment: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(32), default="site")  # site, bot
    tg_id: Mapped[int | None] = mapped_column(BigInteger)  # если заявку оставили из бота
    status: Mapped[LeadStatus] = mapped_column(_enum(LeadStatus), default=LeadStatus.new, index=True)
    # доставили ли уведомление в Telegram (если бот не запущен — заявка всё равно сохранена)
    notified: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_error: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
