"""Main entrypoint for devotional-telegram-bot v2."""

from __future__ import annotations

import logging

from devotional_bot.bot.app import build_application
from devotional_bot.config import get_settings
from devotional_bot.logging_config import configure_logging

logger = logging.getLogger(__name__)


def run() -> None:
    app_settings = get_settings()
    configure_logging(app_settings.log_level)
    logger.info("Starting devotional-telegram-bot (env=%s)...", app_settings.environment)
    application = build_application(app_settings)
    application.run_polling(drop_pending_updates=False)


if __name__ == "__main__":
    run()
