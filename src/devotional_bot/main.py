"""Main entrypoint for devotional-telegram-bot v2 (runs PTB Bot + FastAPI Mini App together)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys

import uvicorn

from devotional_bot.bot.app import build_application
from devotional_bot.bot.container import CONTAINER_KEY, AppContainer
from devotional_bot.config import get_settings
from devotional_bot.logging_config import configure_logging
from devotional_bot.webapp.api import create_webapp

logger = logging.getLogger(__name__)


async def _serve_all() -> None:
    app_settings = get_settings()
    configure_logging(app_settings.log_level)
    logger.info(
        "Starting devotional-telegram-bot (env=%s, webapp_enabled=%s)...",
        app_settings.environment,
        app_settings.webapp_enabled,
    )

    application = build_application(app_settings)
    container: AppContainer = application.bot_data[CONTAINER_KEY]

    stop_event = asyncio.Event()

    def _signal_handler() -> None:
        logger.info("Shutdown signal received; stopping services gracefully...")
        stop_event.set()

    loop = asyncio.get_running_loop()
    if sys.platform != "win32":
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _signal_handler)

    uvicorn_server: uvicorn.Server | None = None
    uvicorn_task: asyncio.Task[None] | None = None

    try:
        async with application:
            if application.post_init is not None:
                await application.post_init(application)

            await application.start()
            assert application.updater is not None
            await application.updater.start_polling(drop_pending_updates=False)
            logger.info("Telegram bot polling started.")

            if app_settings.webapp_enabled:
                fastapi_app = create_webapp(container)
                uv_config = uvicorn.Config(
                    fastapi_app,
                    host=app_settings.webapp_host,
                    port=app_settings.webapp_port,
                    log_level=app_settings.log_level.lower(),
                    proxy_headers=True,
                    forwarded_allow_ips="*",
                )
                uvicorn_server = uvicorn.Server(uv_config)
                uvicorn_task = asyncio.create_task(uvicorn_server.serve(), name="webapp_server")
                logger.info(
                    "Telegram Mini App server listening on http://%s:%d/app",
                    app_settings.webapp_host,
                    app_settings.webapp_port,
                )

            try:
                await stop_event.wait()
            except (KeyboardInterrupt, asyncio.CancelledError):
                pass
            finally:
                if uvicorn_server is not None:
                    uvicorn_server.should_exit = True
                if uvicorn_task is not None:
                    await uvicorn_task
                await application.updater.stop()
                await application.stop()
    finally:
        if application.post_shutdown is not None:
            await application.post_shutdown(application)
        logger.info("Shutdown complete.")


def run() -> None:
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_serve_all())


if __name__ == "__main__":
    run()
