"""Stateless informational handlers (/ayuda, /contacto, /apoyar, /recuento)."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from devotional_bot.bot.container import get_container
from devotional_bot.domain.formatting import escape_html


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None:
        return
    await update.effective_message.reply_text(
        "<b>Comandos disponibles:</b>\n\n"
        "/start — Nueva suscripción o menú principal\n"
        "/estado — Ver el estado y próximo envío de sus suscripciones\n"
        "/ajustar — Ajustar zona horaria, hora o materiales\n"
        "/biblia — Leer la Biblia (ej. <code>/biblia Juan 3:16</code>)\n"
        "/versiculo — Recibir un versículo bíblico aleatorio\n"
        "/cuestionario — Realizar un cuestionario de estudio\n"
        "/recuento — Ver las estadísticas del ministerio\n"
        "/apoyar — Apoyar el ministerio\n"
        "/contacto — Contactar con nosotros\n"
        "/baja — Dejar de recibir los materiales\n"
        "/ayuda — Mostrar esta ayuda",
        parse_mode=ParseMode.HTML,
    )


async def contact_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    container = get_container(context)
    name = escape_html(update.effective_user.first_name)
    await update.effective_message.reply_text(
        f"{name}, para contactar con el responsable de esta iniciativa y su soporte técnico, "
        f"escriba a {escape_html(container.settings.support_contact)} y le atenderá personalmente.\n\n"
        "¡Muchas gracias!",
        parse_mode=ParseMode.HTML,
    )


async def support_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    container = get_container(context)
    name = escape_html(update.effective_user.first_name)

    lines = [
        f"¡Hola, {name}! Muchas gracias por pensar en apoyar nuestro ministerio. "
        "Nosotros asumimos los gastos de servidores y desarrollo por nuestra cuenta y su apoyo es de gran bendición."
    ]
    buttons: list[list[InlineKeyboardButton]] = []
    if container.settings.donation_url:
        buttons.append(
            [InlineKeyboardButton("❤️ Hacer una donación", url=container.settings.donation_url)]
        )
    if container.settings.donation_bank_details:
        lines.append("")
        lines.append(
            "Alternativamente puede usar los siguientes datos:\n\n"
            + escape_html(container.settings.donation_bank_details)
        )
    if not container.settings.donation_url and not container.settings.donation_bank_details:
        lines.append("")
        lines.append(
            f"Para más información sobre cómo apoyar el ministerio, escriba a {escape_html(container.settings.support_contact)}."
        )
    lines.append("")
    lines.append("¡Que nuestro Señor Jesucristo le colme de bendiciones!")

    await update.effective_message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(buttons) if buttons else None,
    )


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    container = get_container(context)
    user = update.effective_user

    if not await container.subscriptions.subscriber_exists(user.id):
        await update.effective_message.reply_text(
            f"Lo siento, {user.first_name}, solo los usuarios registrados pueden ver las estadísticas.\n\n"
            "Marque /start para suscribirse."
        )
        return

    stats = await container.stats.get_public_stats()
    lines = [f"📊 <b>Suscripciones activas:</b> {stats.subscriptions_total}"]
    for title, count in stats.subscriptions_by_material.items():
        lines.append(f"  • {escape_html(title)}: <b>{count}</b>")
    lines.append(f"\n📨 <b>Mensajes enviados:</b> {stats.sent_total}")

    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)
