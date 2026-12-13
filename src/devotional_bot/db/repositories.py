"""Typed async repositories using SQLAlchemy 2.x select/update APIs."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from devotional_bot.db.models import (
    Bible,
    Book,
    Counsel,
    Devotional,
    Promise,
    Question,
    Quiz,
    Statistics,
    Study,
    Subscriber,
    Subscription,
)

STATISTICS_ROW_ID = 1


class SubscriberRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, subscriber_id: int) -> Subscriber | None:
        stmt = (
            select(Subscriber)
            .where(Subscriber.id == subscriber_id)
            .options(selectinload(Subscriber.subscriptions))
        )
        return await self._session.scalar(stmt)

    async def exists(self, subscriber_id: int) -> bool:
        stmt = select(Subscriber.id).where(Subscriber.id == subscriber_id)
        return (await self._session.scalar(stmt)) is not None

    async def list_active(self) -> Sequence[Subscriber]:
        stmt = (
            select(Subscriber)
            .where(Subscriber.is_active.is_(True))
            .options(selectinload(Subscriber.subscriptions))
        )
        return (await self._session.scalars(stmt)).all()

    async def count(self) -> int:
        return int(await self._session.scalar(select(func.count(Subscriber.id))) or 0)

    async def count_timezone_skipped(self) -> int:
        stmt = select(func.count(Subscriber.id)).where(Subscriber.timezone_skipped.is_(True))
        return int(await self._session.scalar(stmt) or 0)

    def add(self, subscriber: Subscriber) -> None:
        self._session.add(subscriber)

    async def delete(self, subscriber: Subscriber) -> None:
        await self._session.delete(subscriber)


class SubscriptionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, subscription_id: uuid.UUID) -> Subscription | None:
        stmt = (
            select(Subscription)
            .where(Subscription.id == subscription_id)
            .options(selectinload(Subscription.subscriber))
        )
        return await self._session.scalar(stmt)

    async def get_by_subscriber_and_title(
        self, subscriber_id: int, title: str
    ) -> Subscription | None:
        stmt = select(Subscription).where(
            Subscription.subscriber_id == subscriber_id,
            Subscription.title == title,
        )
        return await self._session.scalar(stmt)

    async def list_due(self, now_utc: datetime) -> Sequence[Subscription]:
        stmt = (
            select(Subscription)
            .join(Subscriber, Subscription.subscriber_id == Subscriber.id)
            .where(
                Subscription.is_active.is_(True),
                Subscriber.is_active.is_(True),
                Subscription.next_send_at_utc <= now_utc,
            )
            .options(selectinload(Subscription.subscriber))
            .order_by(Subscription.next_send_at_utc)
        )
        return (await self._session.scalars(stmt)).all()

    async def list_all_active(self) -> Sequence[Subscription]:
        stmt = (
            select(Subscription)
            .join(Subscriber, Subscription.subscriber_id == Subscriber.id)
            .where(Subscription.is_active.is_(True), Subscriber.is_active.is_(True))
            .options(selectinload(Subscription.subscriber))
        )
        return (await self._session.scalars(stmt)).all()

    async def list_study_subscriptions(self, subscriber_id: int) -> Sequence[Subscription]:
        stmt = (
            select(Subscription)
            .where(
                Subscription.subscriber_id == subscriber_id,
                Subscription.is_active.is_(True),
                Subscription.title.ilike("Estudio%"),
            )
            .order_by(Subscription.created_at)
        )
        return (await self._session.scalars(stmt)).all()

    async def count(self) -> int:
        return int(await self._session.scalar(select(func.count(Subscription.id))) or 0)

    async def count_by_title(self) -> dict[str, int]:
        stmt = select(Subscription.title, func.count(Subscription.id)).group_by(Subscription.title)
        rows = (await self._session.execute(stmt)).all()
        return {str(title): int(cnt) for title, cnt in rows}

    def add(self, subscription: Subscription) -> None:
        self._session.add(subscription)

    async def delete(self, subscription: Subscription) -> None:
        await self._session.delete(subscription)


class ContentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_devotional(self, name: str, month: int, day: int) -> Devotional | None:
        stmt = select(Devotional).where(
            Devotional.name == name,
            Devotional.month == month,
            Devotional.day == day,
        )
        return await self._session.scalar(stmt)

    async def count_devotionals(self, name: str) -> int:
        stmt = select(func.count(Devotional.id)).where(Devotional.name == name)
        return int(await self._session.scalar(stmt) or 0)

    async def get_book_chapter(self, name: str, chapter_number: int) -> Book | None:
        stmt = select(Book).where(Book.name == name, Book.chapter_number == chapter_number)
        return await self._session.scalar(stmt)

    async def count_book_chapters(self, name: str) -> int:
        stmt = select(func.count(Book.id)).where(Book.name == name)
        return int(await self._session.scalar(stmt) or 0)

    async def get_study_day(self, book_name: str, day: int) -> Study | None:
        stmt = select(Study).where(Study.book_name == book_name, Study.day == day)
        return await self._session.scalar(stmt)

    async def get_first_study_for_book(self, book_name: str) -> Study | None:
        stmt = select(Study).where(Study.book_name == book_name).order_by(Study.day).limit(1)
        return await self._session.scalar(stmt)

    async def count_study_days(self, book_name: str) -> int:
        stmt = select(func.count(Study.id)).where(Study.book_name == book_name)
        return int(await self._session.scalar(stmt) or 0)

    async def count_study_days_in_chapter(self, book_name: str, chapter_number: int) -> int:
        stmt = select(func.count(Study.id)).where(
            Study.book_name == book_name, Study.chapter_number == chapter_number
        )
        return int(await self._session.scalar(stmt) or 0)

    async def get_promise(self, random_order: int) -> Promise | None:
        stmt = select(Promise).where(Promise.random_order == random_order)
        return await self._session.scalar(stmt)

    async def count_promises(self) -> int:
        return int(await self._session.scalar(select(func.count(Promise.id))) or 0)

    async def get_counsel(self, random_order: int) -> Counsel | None:
        stmt = select(Counsel).where(Counsel.random_order == random_order)
        return await self._session.scalar(stmt)

    async def count_counsels(self) -> int:
        return int(await self._session.scalar(select(func.count(Counsel.id))) or 0)

    async def get_bible_verse_by_global_number(self, verse_bible_number: int) -> Bible | None:
        stmt = select(Bible).where(Bible.verse_bible_number == verse_bible_number)
        return await self._session.scalar(stmt)

    async def get_bible_chapter(self, book_abbr: str, chapter_number: int) -> Sequence[Bible]:
        stmt = (
            select(Bible)
            .where(Bible.book_abbr == book_abbr, Bible.chapter_number == chapter_number)
            .order_by(Bible.verse_chapter_number)
        )
        return (await self._session.scalars(stmt)).all()

    async def get_bible_verse(
        self, book_abbr: str, chapter_number: int, verse_number: int
    ) -> Bible | None:
        stmt = select(Bible).where(
            Bible.book_abbr == book_abbr,
            Bible.chapter_number == chapter_number,
            Bible.verse_chapter_number == verse_number,
        )
        return await self._session.scalar(stmt)

    async def get_bible_verse_range(
        self, book_abbr: str, chapter_number: int, start_verse: int, end_verse: int
    ) -> Sequence[Bible]:
        stmt = (
            select(Bible)
            .where(
                Bible.book_abbr == book_abbr,
                Bible.chapter_number == chapter_number,
                Bible.verse_chapter_number >= start_verse,
                Bible.verse_chapter_number <= end_verse,
            )
            .order_by(Bible.verse_chapter_number)
        )
        return (await self._session.scalars(stmt)).all()


class QuizRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_question(
        self, book_name: str, chapter_number: int, number: int
    ) -> Question | None:
        stmt = select(Question).where(
            Question.book_name == book_name,
            Question.chapter_number == chapter_number,
            Question.number == number,
        )
        return await self._session.scalar(stmt)

    async def count_chapter_questions(self, book_name: str, chapter_number: int) -> int:
        stmt = select(func.count(Question.id)).where(
            Question.book_name == book_name,
            Question.chapter_number == chapter_number,
        )
        return int(await self._session.scalar(stmt) or 0)

    async def get_most_recent_quiz(self, subscription_id: uuid.UUID) -> Quiz | None:
        stmt = (
            select(Quiz)
            .where(Quiz.subscription_id == subscription_id)
            .order_by(Quiz.completed_at.desc())
            .limit(1)
        )
        return await self._session.scalar(stmt)

    async def get_average_knowledge(self, subscription_id: uuid.UUID) -> float:
        stmt = select(func.avg(Quiz.knowledge)).where(Quiz.subscription_id == subscription_id)
        avg = await self._session.scalar(stmt)
        return float(avg) if avg is not None else 0.0

    def add_quiz(self, quiz: Quiz) -> None:
        self._session.add(quiz)


class StatisticsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_or_create(self) -> Statistics:
        stats = await self._session.get(Statistics, STATISTICS_ROW_ID)
        if stats is None:
            stats = Statistics(id=STATISTICS_ROW_ID)
            self._session.add(stats)
            await self._session.flush()
        return stats

    async def increment(self, field_name: str, amount: int = 1) -> None:
        stats = await self.get_or_create()
        current = int(getattr(stats, field_name) or 0)
        setattr(stats, field_name, current + amount)

    async def touch_registered(self, when: datetime | None = None) -> None:
        stats = await self.get_or_create()
        ts = when or datetime.now(UTC)
        current = stats.last_registered_at
        if current is not None and current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        if current is None or current <= ts:
            stats.last_registered_at = ts

    async def touch_subscribed(self, when: datetime | None = None) -> None:
        stats = await self.get_or_create()
        ts = when or datetime.now(UTC)
        current = stats.last_subscribed_at
        if current is not None and current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        if current is None or current <= ts:
            stats.last_subscribed_at = ts

    async def set_tzdata_version(self, version: str) -> None:
        stats = await self.get_or_create()
        stats.tzdata_version = version
