"""Official Telegram Bot API UI setup (commands menu, chat menu button, bot profile)."""

from __future__ import annotations

import logging

from telegram import (
    Bot,
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    MenuButtonCommands,
    MenuButtonWebApp,
    WebAppInfo,
)
from telegram.error import TelegramError

from devotional_bot.config import Settings

logger = logging.getLogger(__name__)

USER_COMMANDS: tuple[BotCommand, ...] = (
    BotCommand("start", "Nueva suscripción o menú principal"),
    BotCommand("ajustar", "Preferencias y ajustes de sus suscripciones"),
    BotCommand("estado", "Ver estado y próximo envío de sus suscripciones"),
    BotCommand("biblia", "Leer pasajes de la Biblia (ej. /biblia Juan 3:16)"),
    BotCommand("versiculo", "Recibir un versículo bíblico aleatorio"),
    BotCommand("cuestionario", "Realizar cuestionario de estudio"),
    BotCommand("recuento", "Ver estadísticas del ministerio"),
    BotCommand("apoyar", "Apoyar el ministerio"),
    BotCommand("contacto", "Contactar con soporte"),
    BotCommand("ayuda", "Lista de comandos disponibles"),
    BotCommand("baja", "Dejar de recibir los materiales"),
)

ADMIN_EXTRA_COMMANDS: tuple[BotCommand, ...] = (
    BotCommand("admin", "Opciones de administrador"),
    BotCommand("admin_recuento", "Estadísticas avanzadas"),
    BotCommand("admin_mensaje", "Enviar anuncio a todos los suscriptores"),
    BotCommand("admin_rafaga", "Reenviar lecturas de una fecha (mes-día)"),
)


async def configure_telegram_ui(bot: Bot, settings: Settings) -> None:
    """Register official Telegram Bot UI metadata on startup."""
    try:
        # 1. Scoped command menus (public default vs admin-only chat)
        await bot.set_my_commands(list(USER_COMMANDS), scope=BotCommandScopeDefault())
        try:
            await bot.set_my_commands(
                list(USER_COMMANDS + ADMIN_EXTRA_COMMANDS),
                scope=BotCommandScopeChat(chat_id=settings.admin_chat_id),
            )
        except TelegramError as exc:
            logger.warning("Could not set admin-scoped commands (chat_id=%s): %s", settings.admin_chat_id, exc)

        # 2. Persistent Chat Menu Button (Mini App when WEBAPP_URL is configured, else Commands)
        if settings.webapp_url:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="⚙️ Ajustes",
                    web_app=WebAppInfo(url=settings.webapp_url),
                )
            )
            logger.info("Configured Telegram MenuButtonWebApp -> %s", settings.webapp_url)
        else:
            await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
            logger.info("Configured Telegram MenuButtonCommands (native Bot UI).")

        # 3. Official Bot Profile short description
        await bot.set_my_short_description(
            short_description=(
                "Ministerio Una Mirada de Fe y Esperanza — Devocionales, lecturas y Biblia cada día."
            )
        )
    except TelegramError as exc:
        logger.warning("Failed to configure one or more Telegram UI settings: %s", exc)


async def fetch_bot_profile_photo_bytes(bot: Bot) -> bytes | None:
    """Download the bot's own Telegram profile photo (if configured) for Mini App branding."""
    try:
        me = await bot.get_me()
        photos = await bot.get_user_profile_photos(me.id, limit=1)
        if not photos.photos:
            return None
        largest = photos.photos[0][-1]
        tg_file = await bot.get_file(largest.file_id)
        data = await tg_file.download_as_bytearray()
        return bytes(data)
    except TelegramError as exc:
        logger.debug("Could not fetch bot profile photo: %s", exc)
        return None
