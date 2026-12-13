"""Subscription & subscriber management service (shared by Bot UI and Phase 4 Mini App)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

import tzdata
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devotional_bot.config import Settings
from devotional_bot.db.models import Subscriber, Subscription
from devotional_bot.db.repositories import (
    StatisticsRepository,
    SubscriberRepository,
    SubscriptionRepository,
)
from devotional_bot.domain.catalog import get_material_by_title
from devotional_bot.domain.scheduling import compute_next_send_utc, resolve_timezone
from devotional_bot.domain.timezones import is_valid_iana

logger = logging.getLogger(__name__)


class DuplicateSubscriptionError(ValueError):
    """Raised when a subscriber already has an active subscription to the requested material."""


class InvalidTimezoneError(ValueError):
    """Raised when an invalid IANA timezone identifier is supplied."""


class InvalidMaterialError(ValueError):
    """Raised when an unknown or disabled material title is supplied."""


class SubscriptionService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings

    async def get_subscriber(self, subscriber_id: int) -> Subscriber | None:
        async with self._session_factory() as session:
            return await SubscriberRepository(session).get(subscriber_id)

    async def subscriber_exists(self, subscriber_id: int) -> bool:
        async with self._session_factory() as session:
            return await SubscriberRepository(session).exists(subscriber_id)

    async def set_timezone(
        self,
        subscriber_id: int,
        *,
        time_zone: str | None = None,
        skipped: bool = False,
        now_utc: datetime | None = None,
    ) -> Subscriber:
        """Set or skip the subscriber's timezone and atomically recalculate next_send_at_utc
        for ALL of the subscriber's subscriptions.
        """
        if not skipped and (not time_zone or not is_valid_iana(time_zone)):
            raise InvalidTimezoneError(f"Invalid IANA timezone: {time_zone!r}")

        ts = now_utc or datetime.now(UTC)
        tz = resolve_timezone(
            None if skipped else time_zone,
            skipped,
            default_skipped_tz=self._settings.default_skipped_timezone,
        )

        async with self._session_factory() as session:
            sub_repo = SubscriberRepository(session)
            stats_repo = StatisticsRepository(session)
            subscriber = await sub_repo.get(subscriber_id)
            is_new = subscriber is None

            if subscriber is None:
                subscriber = Subscriber(
                    id=subscriber_id,
                    time_zone=None if skipped else time_zone,
                    timezone_skipped=skipped,
                    is_active=True,
                    created_at=ts,
                )
                sub_repo.add(subscriber)
            else:
                subscriber.time_zone = None if skipped else time_zone
                subscriber.timezone_skipped = skipped
                subscriber.is_active = True

                # Atomically recompute ALL existing subscriptions for this subscriber
                for subscription in subscriber.subscriptions:
                    if skipped:
                        subscription.preferred_hour = self._settings.default_skipped_hour
                        subscription.preferred_minute = 0
                        subscription.content_day_offset = 1
                    else:
                        subscription.content_day_offset = 0

                    sched = compute_next_send_utc(
                        tz=tz,
                        preferred_hour=subscription.preferred_hour,
                        preferred_minute=subscription.preferred_minute,
                        now_utc=ts,
                        last_sent_local_date=subscription.last_sent_local_date,
                    )
                    subscription.next_send_at_utc = sched.next_send_at_utc

            if is_new:
                await stats_repo.touch_registered(ts)

            await session.commit()
            return await sub_repo.get(subscriber_id) or subscriber

    async def add_subscription(
        self,
        subscriber_id: int,
        *,
        title: str,
        preferred_hour: int | None = None,
        preferred_minute: int = 0,
        time_zone: str | None = None,
        timezone_skipped: bool | None = None,
        now_utc: datetime | None = None,
    ) -> Subscription:
        """Create a new subscription with accurate DST-aware next_send_at_utc."""
        spec = get_material_by_title(title)
        if spec is None:
            raise InvalidMaterialError(f"Unknown material: {title!r}")

        ts = now_utc or datetime.now(UTC)
        async with self._session_factory() as session:
            sub_repo = SubscriberRepository(session)
            subs_repo = SubscriptionRepository(session)
            stats_repo = StatisticsRepository(session)

            subscriber = await sub_repo.get(subscriber_id)
            created_subscriber = False
            if subscriber is None:
                skipped = bool(timezone_skipped) if timezone_skipped is not None else (time_zone is None)
                if not skipped and (not time_zone or not is_valid_iana(time_zone)):
                    raise InvalidTimezoneError(f"Invalid IANA timezone: {time_zone!r}")
                subscriber = Subscriber(
                    id=subscriber_id,
                    time_zone=None if skipped else time_zone,
                    timezone_skipped=skipped,
                    is_active=True,
                    created_at=ts,
                )
                sub_repo.add(subscriber)
                await session.flush()
                created_subscriber = True
            else:
                if timezone_skipped is not None:
                    subscriber.timezone_skipped = timezone_skipped
                    subscriber.time_zone = None if timezone_skipped else (time_zone or subscriber.time_zone)
                elif time_zone is not None:
                    if not is_valid_iana(time_zone):
                        raise InvalidTimezoneError(f"Invalid IANA timezone: {time_zone!r}")
                    subscriber.time_zone = time_zone
                    subscriber.timezone_skipped = False

            existing = await subs_repo.get_by_subscriber_and_title(subscriber_id, title)
            if existing is not None:
                raise DuplicateSubscriptionError(f"Already subscribed to {title!r}")

            if subscriber.timezone_skipped:
                hour = self._settings.default_skipped_hour
                minute = 0
                content_offset = 1
            else:
                hour = preferred_hour if preferred_hour is not None else self._settings.default_skipped_hour
                minute = preferred_minute
                content_offset = 0

            tz = resolve_timezone(
                subscriber.time_zone,
                subscriber.timezone_skipped,
                default_skipped_tz=self._settings.default_skipped_timezone,
            )
            sched = compute_next_send_utc(
                tz=tz,
                preferred_hour=hour,
                preferred_minute=minute,
                now_utc=ts,
            )

            subscription = Subscription(
                subscriber_id=subscriber_id,
                title=title,
                preferred_hour=hour,
                preferred_minute=minute,
                content_day_offset=content_offset,
                next_send_at_utc=sched.next_send_at_utc,
                delivered_days=0,
                is_active=True,
                created_at=ts,
            )
            subs_repo.add(subscription)

            if created_subscriber:
                await stats_repo.touch_registered(ts)
            await stats_repo.touch_subscribed(ts)

            await session.commit()
            return subscription

    async def update_subscription_time(
        self,
        subscriber_id: int,
        subscription_id: uuid.UUID,
        *,
        preferred_hour: int,
        preferred_minute: int = 0,
        now_utc: datetime | None = None,
    ) -> Subscription | None:
        ts = now_utc or datetime.now(UTC)
        async with self._session_factory() as session:
            subs_repo = SubscriptionRepository(session)
            subscription = await subs_repo.get(subscription_id)
            if subscription is None or subscription.subscriber_id != subscriber_id:
                return None
            if subscription.subscriber.timezone_skipped:
                raise InvalidTimezoneError(
                    "Cannot set custom delivery hour while timezone is skipped."
                )

            tz = resolve_timezone(
                subscription.subscriber.time_zone,
                subscription.subscriber.timezone_skipped,
                default_skipped_tz=self._settings.default_skipped_timezone,
            )
            subscription.preferred_hour = preferred_hour
            subscription.preferred_minute = preferred_minute
            sched = compute_next_send_utc(
                tz=tz,
                preferred_hour=preferred_hour,
                preferred_minute=preferred_minute,
                now_utc=ts,
                last_sent_local_date=subscription.last_sent_local_date,
            )
            subscription.next_send_at_utc = sched.next_send_at_utc
            await session.commit()
            return subscription

    async def update_subscription_material(
        self,
        subscriber_id: int,
        subscription_id: uuid.UUID,
        *,
        new_title: str,
    ) -> Subscription | None:
        if get_material_by_title(new_title) is None:
            raise InvalidMaterialError(f"Unknown material: {new_title!r}")

        async with self._session_factory() as session:
            subs_repo = SubscriptionRepository(session)
            subscription = await subs_repo.get(subscription_id)
            if subscription is None or subscription.subscriber_id != subscriber_id:
                return None

            duplicate = await subs_repo.get_by_subscriber_and_title(subscriber_id, new_title)
            if duplicate is not None and duplicate.id != subscription_id:
                raise DuplicateSubscriptionError(f"Already subscribed to {new_title!r}")

            subscription.title = new_title
            await session.commit()
            return subscription

    async def delete_subscription(
        self, subscriber_id: int, subscription_id: uuid.UUID
    ) -> bool:
        async with self._session_factory() as session:
            subs_repo = SubscriptionRepository(session)
            subscription = await subs_repo.get(subscription_id)
            if subscription is None or subscription.subscriber_id != subscriber_id:
                return False
            await subs_repo.delete(subscription)
            await StatisticsRepository(session).increment("unsubscribed")
            await session.commit()
            return True

    async def delete_subscriber(self, subscriber_id: int) -> bool:
        async with self._session_factory() as session:
            sub_repo = SubscriberRepository(session)
            subscriber = await sub_repo.get(subscriber_id)
            if subscriber is None:
                return False
            await sub_repo.delete(subscriber)
            await StatisticsRepository(session).increment("unsubscribed")
            await session.commit()
            return True

    async def get_study_subscriptions(self, subscriber_id: int) -> list[Subscription]:
        async with self._session_factory() as session:
            return list(await SubscriptionRepository(session).list_study_subscriptions(subscriber_id))

    async def recompute_schedules_if_tzdata_changed(
        self, *, now_utc: datetime | None = None
    ) -> int:
        """Recompute next_send_at_utc for all active subscriptions if IANA tzdata updated."""
        current_version = getattr(tzdata, "__version__", "unknown")
        ts = now_utc or datetime.now(UTC)
        updated = 0

        async with self._session_factory() as session:
            stats_repo = StatisticsRepository(session)
            stats = await stats_repo.get_or_create()
            if stats.tzdata_version == current_version:
                return 0

            subs_repo = SubscriptionRepository(session)
            subscriptions = await subs_repo.list_all_active()
            for sub in subscriptions:
                tz = resolve_timezone(
                    sub.subscriber.time_zone,
                    sub.subscriber.timezone_skipped,
                    default_skipped_tz=self._settings.default_skipped_timezone,
                )
                sched = compute_next_send_utc(
                    tz=tz,
                    preferred_hour=sub.preferred_hour,
                    preferred_minute=sub.preferred_minute,
                    now_utc=ts,
                    last_sent_local_date=sub.last_sent_local_date,
                )
                if sub.next_send_at_utc != sched.next_send_at_utc:
                    sub.next_send_at_utc = sched.next_send_at_utc
                    updated += 1

            stats.tzdata_version = current_version
            await session.commit()

        logger.info(
            "IANA tzdata version synced to %s; recalculated %d subscription schedule(s).",
            current_version,
            updated,
        )
        return updated
