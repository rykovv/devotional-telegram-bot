"""Dependency injection container stored in Application.bot_data."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from telegram.ext import ContextTypes

from devotional_bot.config import Settings
from devotional_bot.services.content import ContentService
from devotional_bot.services.delivery import DeliveryService
from devotional_bot.services.quiz import QuizService
from devotional_bot.services.stats import StatsService
from devotional_bot.services.subscriptions import SubscriptionService

CONTAINER_KEY = "container"


@dataclass(slots=True)
class AppContainer:
    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    subscriptions: SubscriptionService
    content: ContentService
    delivery: DeliveryService
    quiz: QuizService
    stats: StatsService
    bot_logo_bytes: bytes | None = None

    async def close(self) -> None:
        await self.engine.dispose()


def get_container(context: ContextTypes.DEFAULT_TYPE) -> AppContainer:
    return context.bot_data[CONTAINER_KEY]
