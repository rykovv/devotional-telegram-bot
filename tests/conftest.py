"""Shared pytest fixtures for unit and integration tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from devotional_bot.config import Settings
from devotional_bot.db.engine import create_engine_from_url, create_session_factory
from devotional_bot.db.models import Base


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        bot_token="1234567890:TEST_TOKEN_FOR_AUTOMATED_TESTS_ONLY",
        admin_chat_id=999999,
        database_url="sqlite+aiosqlite:///:memory:",
        content_folder=Path("files"),
        environment="test",
        max_send_retries=2,
        max_resend_delay_seconds=1,
        enable_studies=True,
    )


@pytest_asyncio.fixture
async def db_engine() -> AsyncEngine:
    engine = create_engine_from_url("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
def session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(db_engine)


@dataclass
class FakeBot:
    sent_messages: list[tuple[int | str, str, str | None]] = field(default_factory=list)
    sent_documents: list[tuple[int | str, str]] = field(default_factory=list)
    fail_for_chat: dict[int | str, Exception] = field(default_factory=dict)
    commands_calls: list[tuple[list[Any], Any]] = field(default_factory=list)
    menu_button: Any = None
    short_description: str | None = None

    async def send_message(
        self,
        chat_id: int | str,
        text: str,
        parse_mode: str | None = None,
    ) -> None:
        if chat_id in self.fail_for_chat:
            raise self.fail_for_chat[chat_id]
        self.sent_messages.append((chat_id, text, parse_mode))

    async def send_document(self, chat_id: int | str, document: str) -> None:
        if chat_id in self.fail_for_chat:
            raise self.fail_for_chat[chat_id]
        self.sent_documents.append((chat_id, document))

    async def set_my_commands(self, commands: list[Any], scope: Any = None) -> None:
        self.commands_calls.append((commands, scope))

    async def set_chat_menu_button(self, menu_button: Any = None) -> None:
        self.menu_button = menu_button

    async def set_my_short_description(self, short_description: str | None = None) -> None:
        self.short_description = short_description
