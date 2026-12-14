"""SQLAlchemy 2.x typed ORM models with proper data types and indexes."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Portable JSON type: native JSONB on PostgreSQL, standard JSON on SQLite (tests)
JsonType = JSON().with_variant(JSONB(), "postgresql")


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Subscriber(Base):
    __tablename__ = "subscribers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    time_zone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timezone_skipped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    subscriptions: Mapped[list[Subscription]] = relationship(
        "Subscription",
        back_populates="subscriber",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="Subscription.created_at",
    )

    def has_subscriptions(self) -> bool:
        return len(self.subscriptions) > 0

    def is_subscribed_to(self, title: str) -> bool:
        return any(s.title == title for s in self.subscriptions)


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        UniqueConstraint("subscriber_id", "title", name="uq_subscriptions_subscriber_title"),
        Index("ix_subscriptions_due", "is_active", "next_send_at_utc"),
        Index("ix_subscriptions_subscriber_id", "subscriber_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    subscriber_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("subscribers.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False)

    # Immutable user scheduling intent (never mutated for DST)
    preferred_hour: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=22)
    preferred_minute: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    # +1 for skipped-timezone users (10pm Pacific previous day sends tomorrow's content)
    content_day_offset: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)

    # Event-driven UTC scheduling & strict idempotency
    next_send_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_sent_local_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    delivered_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    subscriber: Mapped[Subscriber] = relationship("Subscriber", back_populates="subscriptions")
    quizzes: Mapped[list[Quiz]] = relationship(
        "Quiz",
        back_populates="subscription",
        cascade="all, delete-orphan",
        lazy="raise",
    )


class Statistics(Base):
    __tablename__ = "statistics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    last_registered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_subscribed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sent: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    unsubscribed: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    quizzes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    bible_queries: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    prophetic_queries: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tzdata_version: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Devotional(Base):
    __tablename__ = "devotionals"
    __table_args__ = (Index("ix_devotionals_name_month_day", "name", "month", "day"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    title_date: Mapped[str] = mapped_column(String(512), nullable=False)
    title: Mapped[str] = mapped_column(String(768), nullable=False)
    date: Mapped[str] = mapped_column(String(128), nullable=False)
    month: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    day: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    verse: Mapped[str] = mapped_column(String(1024), nullable=False)
    paragraphs_count: Mapped[int] = mapped_column(Integer, nullable=False)
    paragraphs: Mapped[list[str]] = mapped_column(JsonType, nullable=False)
    year_day: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    urls: Mapped[dict[str, str]] = mapped_column(JsonType, nullable=False, default=dict)
    telegram_file_ids: Mapped[dict[str, list[str]]] = mapped_column(
        JsonType, nullable=False, default=dict
    )
    optional: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)


class Book(Base):
    __tablename__ = "books"
    __table_args__ = (Index("ix_books_name_chapter", "name", "chapter_number"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    chapter_number: Mapped[int] = mapped_column(Integer, nullable=False)
    chapter_title: Mapped[str] = mapped_column(String(768), nullable=False)
    paragraphs_count: Mapped[int] = mapped_column(Integer, nullable=False)
    paragraphs: Mapped[list[str]] = mapped_column(JsonType, nullable=False)
    urls: Mapped[dict[str, str]] = mapped_column(JsonType, nullable=False, default=dict)
    telegram_file_ids: Mapped[dict[str, list[str]]] = mapped_column(
        JsonType, nullable=False, default=dict
    )
    optional: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)


class Study(Base):
    __tablename__ = "studies"
    __table_args__ = (
        Index("ix_studies_book_day", "book_name", "day"),
        Index("ix_studies_book_chapter", "book_name", "chapter_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_name: Mapped[str] = mapped_column(String(256), nullable=False)
    study_name: Mapped[str] = mapped_column(String(256), nullable=False)
    chapter_number: Mapped[int] = mapped_column(Integer, nullable=False)
    chapter_title: Mapped[str] = mapped_column(String(768), nullable=False)
    day: Mapped[int] = mapped_column(Integer, nullable=False)
    verse: Mapped[str] = mapped_column(String(1024), nullable=False)
    paragraphs_count: Mapped[int] = mapped_column(Integer, nullable=False)
    paragraphs: Mapped[list[str]] = mapped_column(JsonType, nullable=False)
    chapter_paragraphs: Mapped[str] = mapped_column(String(32), nullable=False)
    questions: Mapped[str] = mapped_column(String(32), nullable=False)
    urls: Mapped[dict[str, str]] = mapped_column(JsonType, nullable=False, default=dict)
    telegram_file_ids: Mapped[dict[str, list[str]]] = mapped_column(
        JsonType, nullable=False, default=dict
    )
    optional: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        Index("ix_questions_book_chapter_number", "book_name", "chapter_number", "number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_name: Mapped[str] = mapped_column(String(256), nullable=False)
    study_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    chapter_number: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    question: Mapped[str] = mapped_column(String(1024), nullable=False)
    options: Mapped[list[str]] = mapped_column(JsonType, nullable=False)
    correct_option: Mapped[str] = mapped_column(String(16), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    optional: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)


class Quiz(Base):
    __tablename__ = "quizzes"
    __table_args__ = (Index("ix_quizzes_subscription_completed", "subscription_id", "completed_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    book_name: Mapped[str] = mapped_column(String(256), nullable=False)
    study_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    day: Mapped[int] = mapped_column(Integer, nullable=False)
    chapter: Mapped[int] = mapped_column(Integer, nullable=False)
    questions: Mapped[str | None] = mapped_column(String(32), nullable=True)
    correct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    wrong: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    knowledge: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    chapter_quiz: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    subscription: Mapped[Subscription] = relationship("Subscription", back_populates="quizzes")


class Bible(Base):
    __tablename__ = "bible"
    __table_args__ = (
        Index("ix_bible_lookup", "book_abbr", "chapter_number", "verse_chapter_number"),
        Index("ix_bible_verse_number", "verse_bible_number", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_name: Mapped[str] = mapped_column(String(64), nullable=False)
    book_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    book_abbr: Mapped[str] = mapped_column(String(8), nullable=False)
    chapter_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    verse_chapter_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    verse_book_number: Mapped[int] = mapped_column(Integer, nullable=False)
    verse_bible_number: Mapped[int] = mapped_column(Integer, nullable=False)
    verse: Mapped[str] = mapped_column(Text, nullable=False)
    urls: Mapped[dict[str, str] | None] = mapped_column(JsonType, nullable=True)
    telegram_file_ids: Mapped[dict[str, list[str]] | None] = mapped_column(JsonType, nullable=True)
    optional: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)


class Promise(Base):
    __tablename__ = "promises"
    __table_args__ = (Index("ix_promises_random_order", "random_order"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    original_order: Mapped[int] = mapped_column(Integer, nullable=False)
    random_order: Mapped[int] = mapped_column(Integer, nullable=False)
    verse_bible_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    optional: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)


class Counsel(Base):
    __tablename__ = "counsels"
    __table_args__ = (Index("ix_counsels_random_order", "random_order"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    original_order: Mapped[int] = mapped_column(Integer, nullable=False)
    random_order: Mapped[int] = mapped_column(Integer, nullable=False)
    counsel: Mapped[str] = mapped_column(Text, nullable=False)
    reference: Mapped[str] = mapped_column(String(256), nullable=False)
    optional: Mapped[dict[str, Any] | None] = mapped_column(JsonType, nullable=True)
