"""PTB v22 Application builder, handler registration, and async JobQueue wiring."""

from __future__ import annotations

import logging
from datetime import timedelta

import httpx
from telegram.ext import (
    AIORateLimiter,
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest

from devotional_bot.bot.container import CONTAINER_KEY, AppContainer, get_container
from devotional_bot.bot.handlers import admin, bible, info, quiz, settings
from devotional_bot.bot.ui_setup import configure_telegram_ui, fetch_bot_profile_photo_bytes
from devotional_bot.config import Settings
from devotional_bot.db.engine import create_engine_from_url, create_session_factory
from devotional_bot.services.content import ContentService
from devotional_bot.services.delivery import DeliveryService
from devotional_bot.services.quiz import QuizService
from devotional_bot.services.stats import StatsService
from devotional_bot.services.subscriptions import SubscriptionService

logger = logging.getLogger(__name__)


async def _delivery_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    container = get_container(context)
    await container.delivery.send_due(context.bot)


async def _health_check_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    container = get_container(context)
    max_silence = timedelta(
        seconds=max(container.settings.delivery_poll_seconds * 5, 900)
    )
    alert = container.stats.check_delivery_health(
        started_at=container.delivery.started_at,
        last_send_at=container.delivery.last_send_at,
        max_silence=max_silence,
    )
    if alert is not None:
        await container.delivery.report_admin_error(context.bot, alert)


async def _error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled exception while processing update %r", update, exc_info=context.error)


async def _post_init(application: Application) -> None:
    container: AppContainer = application.bot_data[CONTAINER_KEY]
    await configure_telegram_ui(application.bot, container.settings)
    container.bot_logo_bytes = await fetch_bot_profile_photo_bytes(application.bot)
    await container.subscriptions.recompute_schedules_if_tzdata_changed()


async def _post_shutdown(application: Application) -> None:
    container: AppContainer | None = application.bot_data.get(CONTAINER_KEY)
    if container is not None:
        await container.close()


def _build_httpx_request(
    app_settings: Settings, *, read_timeout: float | None = None
) -> HTTPXRequest:
    httpx_kwargs: dict[str, object] = {}
    if app_settings.telegram_force_ipv4 and not app_settings.telegram_proxy_url:
        httpx_kwargs["transport"] = httpx.AsyncHTTPTransport(local_address="0.0.0.0")
    return HTTPXRequest(
        connect_timeout=app_settings.telegram_connect_timeout,
        read_timeout=read_timeout or app_settings.telegram_read_timeout,
        write_timeout=app_settings.telegram_write_timeout,
        proxy=app_settings.telegram_proxy_url,
        httpx_kwargs=httpx_kwargs or None,
    )


def build_application(app_settings: Settings) -> Application:
    """Construct and wire the complete PTB v22 Application (no side effects until run)."""
    engine = create_engine_from_url(app_settings.database_url)
    session_factory = create_session_factory(engine)

    content_service = ContentService(session_factory)
    subscription_service = SubscriptionService(session_factory, app_settings)
    delivery_service = DeliveryService(session_factory, content_service, app_settings)
    quiz_service = QuizService(session_factory)
    stats_service = StatsService(session_factory, include_studies=app_settings.enable_studies)

    container = AppContainer(
        settings=app_settings,
        engine=engine,
        session_factory=session_factory,
        subscriptions=subscription_service,
        content=content_service,
        delivery=delivery_service,
        quiz=quiz_service,
        stats=stats_service,
    )

    application = (
        Application.builder()
        .token(app_settings.bot_token)
        .request(_build_httpx_request(app_settings))
        .get_updates_request(_build_httpx_request(app_settings, read_timeout=30.0))
        .rate_limiter(AIORateLimiter(max_retries=3))
        .post_init(_post_init)
        .post_shutdown(_post_shutdown)
        .build()
    )
    application.bot_data[CONTAINER_KEY] = container

    # Independent command handlers (stateless commands are NEVER blocked by active UI flows!)
    application.add_handler(CommandHandler("start", settings.start_command))
    application.add_handler(CommandHandler("ajustar", settings.adjust_command))
    application.add_handler(CommandHandler("estado", settings.status_command))
    application.add_handler(CommandHandler("baja", settings.unsubscribe_command))
    application.add_handler(CommandHandler("cancelar", settings.cancel_command))

    application.add_handler(CommandHandler("biblia", bible.bible_command))
    application.add_handler(CommandHandler("versiculo", bible.prophetic_verse_command))
    application.add_handler(CommandHandler("cuestionario", quiz.quiz_command))

    application.add_handler(CommandHandler("ayuda", info.help_command))
    application.add_handler(CommandHandler("contacto", info.contact_command))
    application.add_handler(CommandHandler("apoyar", info.support_command))
    application.add_handler(CommandHandler("recuento", info.stats_command))

    application.add_handler(CommandHandler("admin", admin.admin_options_command))
    application.add_handler(CommandHandler("admin_recuento", admin.admin_stats_command))
    application.add_handler(CommandHandler("admin_mensaje", admin.admin_message_command))
    application.add_handler(CommandHandler("admin_rafaga", admin.admin_burst_command))

    # Inline button callbacks (scoped by prefix)
    application.add_handler(CallbackQueryHandler(settings.settings_callback, pattern=r"^cfg:"))
    application.add_handler(CallbackQueryHandler(quiz.quiz_callback, pattern=r"^quiz:"))
    application.add_handler(CallbackQueryHandler(bible.prophetic_verse_callback, pattern=r"^bible:"))

    # Free-text city/country timezone search when awaiting timezone text
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, settings.timezone_text_message)
    )

    application.add_error_handler(_error_handler)

    # Async JobQueue (replaces custom actors/scheduler.py thread and actors/tzkeeper.py)
    if application.job_queue is not None:
        application.job_queue.run_repeating(
            _delivery_job,
            interval=app_settings.delivery_poll_seconds,
            first=5,
            name="delivery_tick",
        )
        application.job_queue.run_repeating(
            _health_check_job,
            interval=app_settings.health_check_minutes * 60,
            first=60,
            name="health_check",
        )

    return application
