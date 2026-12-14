"""Statistics reporting and delivery health monitoring (replaces actuary.py & doctor.py)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devotional_bot.db.repositories import (
    StatisticsRepository,
    SubscriberRepository,
    SubscriptionRepository,
)
from devotional_bot.domain.catalog import available_materials


@dataclass(frozen=True, slots=True)
class PublicStats:
    subscriptions_total: int
    subscriptions_by_material: dict[str, int]
    sent_total: int


@dataclass(frozen=True, slots=True)
class AdminStats:
    subscribers_total: int
    subscriptions_total: int
    subscriptions_by_material: dict[str, int]
    timezone_skipped_total: int
    sent_total: int
    quizzes_total: int
    bible_queries_total: int
    prophetic_queries_total: int
    unsubscribed_total: int
    last_registered_at: datetime | None
    last_subscribed_at: datetime | None
    tzdata_version: str | None


class StatsService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        include_studies: bool = False,
    ) -> None:
        self._session_factory = session_factory
        self._include_studies = include_studies
        self.last_health_check_at: datetime | None = None

    async def get_public_stats(self) -> PublicStats:
        async with self._session_factory() as session:
            subs_repo = SubscriptionRepository(session)
            stats = await StatisticsRepository(session).get_or_create()
            counts_by_title = await subs_repo.count_by_title()
            ordered = {
                m.title: counts_by_title.get(m.title, 0)
                for m in available_materials(include_studies=self._include_studies)
            }
            return PublicStats(
                subscriptions_total=await subs_repo.count(),
                subscriptions_by_material=ordered,
                sent_total=int(stats.sent),
            )

    async def get_admin_stats(self) -> AdminStats:
        async with self._session_factory() as session:
            sub_repo = SubscriberRepository(session)
            subs_repo = SubscriptionRepository(session)
            stats = await StatisticsRepository(session).get_or_create()
            counts_by_title = await subs_repo.count_by_title()
            ordered = {
                m.title: counts_by_title.get(m.title, 0)
                for m in available_materials(include_studies=self._include_studies)
            }
            return AdminStats(
                subscribers_total=await sub_repo.count(),
                subscriptions_total=await subs_repo.count(),
                subscriptions_by_material=ordered,
                timezone_skipped_total=await sub_repo.count_timezone_skipped(),
                sent_total=int(stats.sent),
                quizzes_total=int(stats.quizzes),
                bible_queries_total=int(stats.bible_queries),
                prophetic_queries_total=int(stats.prophetic_queries),
                unsubscribed_total=int(stats.unsubscribed),
                last_registered_at=stats.last_registered_at,
                last_subscribed_at=stats.last_subscribed_at,
                tzdata_version=stats.tzdata_version,
            )

    def check_delivery_health(
        self,
        *,
        started_at: datetime,
        last_send_at: datetime | None,
        max_silence: timedelta = timedelta(minutes=15),
        now_utc: datetime | None = None,
    ) -> str | None:
        """Return an alert string if the delivery tick has gone silent longer than `max_silence`."""
        now = now_utc or datetime.now(UTC)
        self.last_health_check_at = now

        reference = last_send_at or started_at
        elapsed = now - reference
        if elapsed > max_silence:
            if last_send_at is None:
                return f"Delivery scheduler has not completed a tick since startup ({elapsed} elapsed)."
            return (
                f"Delivery scheduler appears stalled: {elapsed} since last tick "
                f"(last run: {last_send_at.isoformat()})."
            )
        return None
