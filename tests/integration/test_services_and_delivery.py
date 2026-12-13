"""Integration tests for SubscriptionService, DeliveryService, QuizService, and Telegram UI setup."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telegram import (
    BotCommandScopeChat,
    BotCommandScopeDefault,
    MenuButtonCommands,
    MenuButtonWebApp,
)
from telegram.error import Forbidden, TimedOut
from tests.conftest import FakeBot

from devotional_bot.bot.ui_setup import configure_telegram_ui
from devotional_bot.config import Settings
from devotional_bot.db.models import Devotional, Question, Study
from devotional_bot.services.content import ContentService
from devotional_bot.services.delivery import DeliveryService
from devotional_bot.services.quiz import QuizService
from devotional_bot.services.stats import StatsService
from devotional_bot.services.subscriptions import DuplicateSubscriptionError, SubscriptionService


@pytest.mark.asyncio
async def test_subscription_timezone_updates_all_subscriptions(
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    svc = SubscriptionService(session_factory, test_settings)
    now = datetime(2026, 6, 15, 0, 0, tzinfo=UTC)

    await svc.set_timezone(101, time_zone="America/Los_Angeles", now_utc=now)
    sub1 = await svc.add_subscription(
        101, title="Devocional: ¡Maranata: El Señor Viene!", preferred_hour=7, now_utc=now
    )
    sub2 = await svc.add_subscription(
        101, title="Devocional: A Fin de Conocerle", preferred_hour=8, now_utc=now
    )

    # Duplicate material must be rejected
    with pytest.raises(DuplicateSubscriptionError):
        await svc.add_subscription(
            101, title="Devocional: ¡Maranata: El Señor Viene!", preferred_hour=9, now_utc=now
        )

    # Switching timezone to Asia/Kolkata (+05:30) must atomically recalculate BOTH subscriptions!
    updated_user = await svc.set_timezone(101, time_zone="Asia/Kolkata", now_utc=now)
    by_id = {s.id: s for s in updated_user.subscriptions}

    # 07:00 IST = 01:30 UTC; 08:00 IST = 02:30 UTC
    assert by_id[sub1.id].next_send_at_utc.replace(tzinfo=UTC) == datetime(
        2026, 6, 15, 1, 30, tzinfo=UTC
    )
    assert by_id[sub2.id].next_send_at_utc.replace(tzinfo=UTC) == datetime(
        2026, 6, 15, 2, 30, tzinfo=UTC
    )


@pytest.mark.asyncio
async def test_delivery_idempotency_isolated_retries_and_broadcast_dedup(
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    # Seed devotional entries for Jan 15 and Nov 1
    async with session_factory() as session:
        session.add_all(
            [
                Devotional(
                    name="¡Maranata: El Señor Viene!",
                    title_date="15 de enero",
                    title="Promesa de invierno",
                    date="15 de enero",
                    month=1,
                    day=15,
                    verse="Juan 14:3",
                    paragraphs_count=1,
                    paragraphs=["Contenido del 15 de enero."],
                    urls={},
                    telegram_file_ids={},
                    year_day=15,
                ),
                Devotional(
                    name="¡Maranata: El Señor Viene!",
                    title_date="1 de noviembre",
                    title="Día de cambio de hora",
                    date="1 de noviembre",
                    month=11,
                    day=1,
                    verse="Salmos 23:1",
                    paragraphs_count=1,
                    paragraphs=["Contenido del 1 de noviembre."],
                    urls={},
                    telegram_file_ids={},
                    year_day=305,
                ),
                Devotional(
                    name="A Fin de Conocerle",
                    title_date="1 de noviembre",
                    title="Segundo devocional",
                    date="1 de noviembre",
                    month=11,
                    day=1,
                    verse="Romanos 8:28",
                    paragraphs_count=1,
                    paragraphs=["Texto AFC."],
                    urls={},
                    telegram_file_ids={},
                    year_day=305,
                ),
            ]
        )
        await session.commit()

    sub_svc = SubscriptionService(session_factory, test_settings)
    content_svc = ContentService(session_factory)
    delivery_svc = DeliveryService(session_factory, content_svc, test_settings)

    # User 1: America/Los_Angeles at 1am on fall-back day (2026-11-01 08:00 UTC PDT)
    before_fallback = datetime(2026, 11, 1, 7, 0, tzinfo=UTC)
    await sub_svc.set_timezone(1, time_zone="America/Los_Angeles", now_utc=before_fallback)
    await sub_svc.add_subscription(
        1, title="Devocional: ¡Maranata: El Señor Viene!", preferred_hour=1, now_utc=before_fallback
    )
    await sub_svc.add_subscription(
        1, title="Devocional: A Fin de Conocerle", preferred_hour=1, now_utc=before_fallback
    )

    # User 2: transient timeout failure (must NOT exhaust retry budget for User 1 or User 3!)
    await sub_svc.set_timezone(2, time_zone="America/Los_Angeles", now_utc=before_fallback)
    await sub_svc.add_subscription(
        2, title="Devocional: ¡Maranata: El Señor Viene!", preferred_hour=1, now_utc=before_fallback
    )

    # User 3: blocked bot (Forbidden -> must be cleanly removed via cascade)
    await sub_svc.set_timezone(3, time_zone="America/Los_Angeles", now_utc=before_fallback)
    await sub_svc.add_subscription(
        3, title="Devocional: ¡Maranata: El Señor Viene!", preferred_hour=1, now_utc=before_fallback
    )

    bot = FakeBot(
        fail_for_chat={
            2: TimedOut("Simulated timeout"),
            3: Forbidden("Forbidden: bot was blocked by the user"),
        }
    )

    # Trigger at 08:00 UTC (first 01:00 AM PDT on fall-back day)
    report1 = await delivery_svc.send_due(
        bot, now_utc=datetime(2026, 11, 1, 8, 0, tzinfo=UTC)
    )
    assert report1.sent == 2  # User 1's two subscriptions succeeded!
    assert report1.failed == 1  # User 2 failed cleanly
    assert report1.deactivated == 1  # User 3 removed cleanly
    assert await sub_svc.subscriber_exists(3) is False

    # Trigger again at 09:00 UTC (second 01:00 AM PST on fall-back day) -> User 1 MUST NOT receive duplicates!
    bot.sent_messages.clear()
    bot.fail_for_chat.pop(2)
    report2 = await delivery_svc.send_due(
        bot, now_utc=datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    )
    user1_msgs = [m for m in bot.sent_messages if m[0] == 1]
    user2_msgs = [m for m in bot.sent_messages if m[0] == 2]
    assert len(user1_msgs) == 0  # Zero duplicate delivery across DST fall-back!
    assert len(user2_msgs) == 1  # User 2 recovered cleanly!
    assert report2.sent == 1

    # Global broadcast must send EXACTLY ONCE to User 1 even though User 1 has 2 subscriptions!
    bot.sent_messages.clear()
    broadcast_report = await delivery_svc.send_global_message(bot, "Anuncio general")
    assert broadcast_report.sent == 2  # User 1 + User 2 (not 3!)
    assert len([m for m in bot.sent_messages if m[0] == 1]) == 1


@pytest.mark.asyncio
async def test_skipped_timezone_winter_delivery_sends_tomorrows_devotional(
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    async with session_factory() as session:
        session.add(
            Devotional(
                name="¡Maranata: El Señor Viene!",
                title_date="15 de enero",
                title="Devocional de mañana",
                date="15 de enero",
                month=1,
                day=15,
                verse="Salmos 1:1",
                paragraphs_count=1,
                paragraphs=["Enviado el 14 de enero a las 10pm PST."],
                urls={},
                telegram_file_ids={},
                year_day=15,
            )
        )
        await session.commit()

    sub_svc = SubscriptionService(session_factory, test_settings)
    content_svc = ContentService(session_factory)
    delivery_svc = DeliveryService(session_factory, content_svc, test_settings)

    # Register in winter (PST = UTC-8): Jan 14 2026 at 20:00 UTC (12:00 PST)
    reg_time = datetime(2026, 1, 14, 20, 0, tzinfo=UTC)
    await sub_svc.set_timezone(55, skipped=True, now_utc=reg_time)
    sub = await sub_svc.add_subscription(
        55, title="Devocional: ¡Maranata: El Señor Viene!", now_utc=reg_time
    )
    # 10pm PST on Jan 14 = Jan 15 06:00 UTC!
    assert sub.next_send_at_utc.replace(tzinfo=UTC) == datetime(
        2026, 1, 15, 6, 0, tzinfo=UTC
    )

    bot = FakeBot()
    report = await delivery_svc.send_due(
        bot, now_utc=datetime(2026, 1, 15, 6, 0, tzinfo=UTC)
    )
    assert report.sent == 1
    assert any("Devocional de mañana" in msg[1] for msg in bot.sent_messages)


@pytest.mark.asyncio
async def test_modernized_quiz_flow_and_stats(
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    async with session_factory() as session:
        session.add(
            Study(
                book_name="El Conflicto de los Siglos",
                study_name="El Tiempo de Estar Preparado",
                chapter_number=1,
                chapter_title="La destrucción de Jerusalén",
                day=1,
                verse="Mateo 24:2",
                paragraphs_count=1,
                paragraphs=["Estudio día 1."],
                chapter_paragraphs="1-5",
                questions="1-2",
                urls={},
                telegram_file_ids={},
            )
        )
        session.add_all(
            [
                Question(
                    book_name="El Conflicto de los Siglos",
                    study_name="El Tiempo de Estar Preparado",
                    chapter_number=1,
                    number=1,
                    question="¿Pregunta 1?",
                    options=["Opción A", "Opción B"],
                    correct_option="a",
                    reference="CS p. 17",
                ),
                Question(
                    book_name="El Conflicto de los Siglos",
                    study_name="El Tiempo de Estar Preparado",
                    chapter_number=1,
                    number=2,
                    question="¿Pregunta 2?",
                    options=["Opción A", "Opción B"],
                    correct_option="b",
                    reference="CS p. 18",
                ),
            ]
        )
        await session.commit()

    sub_svc = SubscriptionService(session_factory, test_settings)
    quiz_svc = QuizService(session_factory)
    stats_svc = StatsService(session_factory, include_studies=True)

    await sub_svc.set_timezone(77, time_zone="Europe/Madrid")
    study_sub = await sub_svc.add_subscription(
        77, title="Estudio: El Conflicto de los Siglos", preferred_hour=8
    )

    # Out-of-range independent quiz must return None gracefully (never IndexError)
    assert (
        await quiz_svc.start_independent_quiz(study_sub, specifier="día", number=999)
        is None
    )

    started = await quiz_svc.start_subscription_quiz(study_sub)
    assert started is not None
    state, step1 = started
    assert not step1.finished
    assert step1.option_letters == ["a", "b"]

    step2 = await quiz_svc.submit_answer(state, "a")
    assert not step2.finished

    final = await quiz_svc.submit_answer(state, "b")
    assert final.finished
    assert "Informe" in final.text

    admin_stats = await stats_svc.get_admin_stats()
    assert admin_stats.quizzes_total == 1


@pytest.mark.asyncio
async def test_official_telegram_ui_setup(test_settings: Settings) -> None:
    bot = FakeBot()
    await configure_telegram_ui(bot, test_settings)  # type: ignore[arg-type]

    assert len(bot.commands_calls) == 2
    assert isinstance(bot.commands_calls[0][1], BotCommandScopeDefault)
    assert isinstance(bot.commands_calls[1][1], BotCommandScopeChat)
    assert isinstance(bot.menu_button, MenuButtonCommands)
    assert bot.short_description is not None

    # When WEBAPP_URL is configured (Phase 4), MenuButton switches automatically to WebApp
    settings_with_webapp = test_settings.model_copy(
        update={"webapp_url": "https://bot.example.com/app"}
    )
    bot2 = FakeBot()
    await configure_telegram_ui(bot2, settings_with_webapp)  # type: ignore[arg-type]
    assert isinstance(bot2.menu_button, MenuButtonWebApp)
    assert bot2.menu_button.web_app.url == "https://bot.example.com/app"


@pytest.mark.asyncio
async def test_application_builder_wires_all_handlers_and_jobs(test_settings: Settings) -> None:
    from devotional_bot.bot.app import build_application
    from devotional_bot.bot.container import CONTAINER_KEY

    app = build_application(test_settings)
    try:
        assert CONTAINER_KEY in app.bot_data
        assert app.job_queue is not None
        job_names = {j.name for j in app.job_queue.jobs()}
        assert {"delivery_tick", "health_check"}.issubset(job_names)
    finally:
        await app.bot_data[CONTAINER_KEY].close()

