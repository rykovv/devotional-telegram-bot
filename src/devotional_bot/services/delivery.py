"""Async delivery engine with DST idempotency, isolated retries, and safe HTML chunking."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telegram.constants import ParseMode
from telegram.error import Forbidden, NetworkError, RetryAfter, TelegramError, TimedOut

from devotional_bot.config import Settings
from devotional_bot.db.models import Subscription
from devotional_bot.db.repositories import (
    StatisticsRepository,
    SubscriberRepository,
    SubscriptionRepository,
)
from devotional_bot.domain.formatting import split_html_message
from devotional_bot.domain.scheduling import (
    compute_content_date,
    compute_next_send_utc,
    resolve_timezone,
)
from devotional_bot.services.content import ContentService

logger = logging.getLogger(__name__)


class BotSenderProtocol(Protocol):
    async def send_message(
        self,
        chat_id: int | str,
        text: str,
        parse_mode: str | None = None,
    ) -> object: ...

    async def send_document(
        self,
        chat_id: int | str,
        document: str,
    ) -> object: ...


@dataclass(slots=True)
class DeliveryReport:
    sent: int = 0
    expired: int = 0
    deactivated: int = 0
    failed: int = 0
    skipped_duplicate: int = 0


class DeliveryService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        content_service: ContentService,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._content = content_service
        self._settings = settings
        self.started_at: datetime = datetime.now(UTC)
        self.last_send_at: datetime | None = None

    async def send_due(
        self,
        bot: BotSenderProtocol,
        *,
        now_utc: datetime | None = None,
    ) -> DeliveryReport:
        """Deliver all due subscriptions whose next_send_at_utc <= now_utc."""
        ts = now_utc or datetime.now(UTC)
        report = DeliveryReport()

        async with self._session_factory() as session:
            due_subscriptions = list(await SubscriptionRepository(session).list_due(ts))

        for sub in due_subscriptions:
            await self._deliver_one_due(bot, sub, ts, report)

        if report.sent > 0:
            async with self._session_factory() as session:
                await StatisticsRepository(session).increment("sent", report.sent)
                await session.commit()

        self.last_send_at = datetime.now(UTC)
        if due_subscriptions:
            logger.info(
                "Delivery tick complete: sent=%d expired=%d deactivated=%d failed=%d dup_skipped=%d",
                report.sent,
                report.expired,
                report.deactivated,
                report.failed,
                report.skipped_duplicate,
            )
        return report

    async def _deliver_one_due(
        self,
        bot: BotSenderProtocol,
        sub: Subscription,
        now_utc: datetime,
        report: DeliveryReport,
    ) -> None:
        tz = resolve_timezone(
            sub.subscriber.time_zone,
            sub.subscriber.timezone_skipped,
            default_skipped_tz=self._settings.default_skipped_timezone,
        )
        # Use scheduled instant (not wall-clock lag) to determine subscriber's local date
        scheduled_utc = (
            sub.next_send_at_utc
            if sub.next_send_at_utc.tzinfo is not None
            else sub.next_send_at_utc.replace(tzinfo=UTC)
        )
        target_local_date = scheduled_utc.astimezone(tz).date()

        # Strict idempotency guard (impossible to double-send on DST fall-back or restart)
        if sub.last_sent_local_date is not None and sub.last_sent_local_date >= target_local_date:
            report.skipped_duplicate += 1
            await self._advance_schedule_only(sub, tz, now_utc)
            return

        next_day_num = sub.delivered_days + 1
        expired = await self._content.is_expired(sub.title, next_day_num)

        if expired:
            expiry_msg = (
                "Querido hermano/hermana,\n\n"
                "Ya ha completado todo el recorrido de su suscripción "
                f"<b>{sub.title}</b>. Nos alegra inmensamente que haya podido "
                "disfrutarla y que nuestros esfuerzos le hayan ayudado.\n\n"
                "Ahora llegó el momento de concluir esta suscripción. Si desea "
                "seguir recibiendo materiales, puede suscribirse de nuevo "
                "marcando /start.\n\n"
                "¡Un gran saludo en Cristo!\n"
                "El equipo de Una Mirada de Fe y Esperanza"
            )
            outcome = await self._send_with_retries(
                bot, sub.subscriber_id, text=expiry_msg, file_ids={}, include_documents=False
            )
            if outcome == "ok":
                async with self._session_factory() as session:
                    db_sub = await SubscriptionRepository(session).get(sub.id)
                    if db_sub is not None:
                        await SubscriptionRepository(session).delete(db_sub)
                        await session.commit()
                report.expired += 1
            elif outcome == "forbidden":
                await self._deactivate_blocked_subscriber(sub.subscriber_id)
                report.deactivated += 1
            else:
                report.failed += 1
            return

        content_date = compute_content_date(
            tz=tz,
            delivery_utc=scheduled_utc,
            content_day_offset=sub.content_day_offset,
        )
        composed = await self._content.compose(
            subscription_title=sub.title,
            content_date=content_date,
            sequence_day=next_day_num,
        )

        outcome = await self._send_with_retries(
            bot,
            sub.subscriber_id,
            text=composed.text,
            file_ids=composed.file_ids,
            include_documents=composed.include_documents,
        )

        if outcome == "ok":
            next_sched = compute_next_send_utc(
                tz=tz,
                preferred_hour=sub.preferred_hour,
                preferred_minute=sub.preferred_minute,
                now_utc=max(now_utc, scheduled_utc),
                last_sent_local_date=target_local_date,
            )
            async with self._session_factory() as session:
                db_sub = await SubscriptionRepository(session).get(sub.id)
                if db_sub is not None:
                    db_sub.last_sent_local_date = target_local_date
                    db_sub.delivered_days = next_day_num
                    db_sub.next_send_at_utc = next_sched.next_send_at_utc
                    await session.commit()
            report.sent += 1
        elif outcome == "forbidden":
            await self._deactivate_blocked_subscriber(sub.subscriber_id)
            report.deactivated += 1
        else:
            report.failed += 1
            await self.report_admin_error(
                bot,
                f"Fallo al enviar '{sub.title}' a {sub.subscriber_id} tras "
                f"{self._settings.max_send_retries} reintentos.",
            )

    async def send_burst(
        self,
        bot: BotSenderProtocol,
        *,
        month: int,
        day: int,
    ) -> DeliveryReport:
        """Admin burst (/admin_rafaga): send a specific calendar date to all active subscriptions."""
        report = DeliveryReport()
        forced_date = date(2024, month, day)  # leap year 2024 allows Feb 29

        async with self._session_factory() as session:
            subscriptions = list(await SubscriptionRepository(session).list_all_active())

        for sub in subscriptions:
            composed = await self._content.compose(
                subscription_title=sub.title,
                content_date=forced_date,
                sequence_day=max(1, sub.delivered_days + 1),
            )
            outcome = await self._send_with_retries(
                bot,
                sub.subscriber_id,
                text=composed.text,
                file_ids=composed.file_ids,
                include_documents=composed.include_documents,
            )
            if outcome == "ok":
                report.sent += 1
            elif outcome == "forbidden":
                await self._deactivate_blocked_subscriber(sub.subscriber_id)
                report.deactivated += 1
            else:
                report.failed += 1

        if report.sent > 0:
            async with self._session_factory() as session:
                await StatisticsRepository(session).increment("sent", report.sent)
                await session.commit()
        return report

    async def send_global_message(
        self,
        bot: BotSenderProtocol,
        message: str,
    ) -> DeliveryReport:
        """Broadcast an admin message once per unique active subscriber (no duplicates)."""
        report = DeliveryReport()
        async with self._session_factory() as session:
            subscribers = list(await SubscriberRepository(session).list_active())

        for subscriber in subscribers:
            outcome = await self._send_with_retries(
                bot,
                subscriber.id,
                text=message,
                file_ids={},
                include_documents=False,
            )
            if outcome == "ok":
                report.sent += 1
            elif outcome == "forbidden":
                await self._deactivate_blocked_subscriber(subscriber.id)
                report.deactivated += 1
            else:
                report.failed += 1

        if report.sent > 0:
            async with self._session_factory() as session:
                await StatisticsRepository(session).increment("sent", report.sent)
                await session.commit()
        return report

    async def report_admin_error(self, bot: BotSenderProtocol, message: str) -> None:
        logger.error("Admin alert: %s", message)
        try:
            for chunk in split_html_message(message):
                await bot.send_message(chat_id=self._settings.admin_chat_id, text=chunk)
        except Exception:
            logger.exception("Failed to send admin error notification.")

    async def _advance_schedule_only(self, sub: Subscription, tz, now_utc: datetime) -> None:
        next_sched = compute_next_send_utc(
            tz=tz,
            preferred_hour=sub.preferred_hour,
            preferred_minute=sub.preferred_minute,
            now_utc=now_utc,
            last_sent_local_date=sub.last_sent_local_date,
        )
        async with self._session_factory() as session:
            db_sub = await SubscriptionRepository(session).get(sub.id)
            if db_sub is not None:
                db_sub.next_send_at_utc = next_sched.next_send_at_utc
                await session.commit()

    async def _deactivate_blocked_subscriber(self, subscriber_id: int) -> None:
        async with self._session_factory() as session:
            sub_repo = SubscriberRepository(session)
            subscriber = await sub_repo.get(subscriber_id)
            if subscriber is not None:
                await sub_repo.delete(subscriber)
                await StatisticsRepository(session).increment("unsubscribed")
                await session.commit()
                logger.info("Removed blocked/deactivated subscriber %s.", subscriber_id)

    async def _send_with_retries(
        self,
        bot: BotSenderProtocol,
        chat_id: int,
        *,
        text: str,
        file_ids: dict[str, list[str]],
        include_documents: bool,
    ) -> str:
        """Send documents + chunked HTML text with isolated per-recipient retry budget.
        Returns one of: 'ok', 'forbidden', 'failed'.
        """
        max_attempts = self._settings.max_send_retries + 1
        chunks = split_html_message(text)
        should_send_docs = include_documents and (
            not self._settings.is_test or self._settings.send_documents_in_test
        )

        for attempt in range(max_attempts):
            try:
                if should_send_docs and file_ids:
                    for file_id_list in file_ids.values():
                        for file_id in file_id_list:
                            await bot.send_document(chat_id=chat_id, document=file_id)

                for chunk in chunks:
                    await bot.send_message(
                        chat_id=chat_id,
                        text=chunk,
                        parse_mode=ParseMode.HTML,
                    )
                return "ok"
            except Forbidden as exc:
                logger.info("Subscriber %s blocked bot or deactivated: %s", chat_id, exc)
                return "forbidden"
            except RetryAfter as exc:
                raw_retry = exc.retry_after
                retry_secs = (
                    raw_retry.total_seconds()
                    if isinstance(raw_retry, timedelta)
                    else float(raw_retry)
                )
                delay = min(retry_secs + 1.0, float(self._settings.max_resend_delay_seconds))
                logger.warning("Rate-limited by Telegram sending to %s; sleeping %.1fs", chat_id, delay)
                await asyncio.sleep(delay)
            except (TimedOut, NetworkError, TelegramError) as exc:
                if attempt + 1 >= max_attempts:
                    logger.error(
                        "Failed sending to %s after %d attempt(s): %s",
                        chat_id,
                        max_attempts,
                        exc,
                    )
                    return "failed"
                backoff = min(2**attempt, self._settings.max_resend_delay_seconds)
                logger.warning(
                    "Transient Telegram error for %s (attempt %d/%d): %s; retrying in %ds",
                    chat_id,
                    attempt + 1,
                    max_attempts,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)

        return "failed"
