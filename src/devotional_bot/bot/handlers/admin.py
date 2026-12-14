"""Administrator-only commands (/admin, /admin_recuento, /admin_mensaje, /admin_rafaga)."""

from __future__ import annotations

from datetime import date

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from devotional_bot.bot.container import get_container
from devotional_bot.domain.formatting import escape_html, format_admin_broadcast


def _is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user = update.effective_user
    if user is None:
        return False
    return user.id == get_container(context).settings.admin_chat_id


async def admin_options_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or not _is_admin(update, context):
        return
    await update.effective_message.reply_text(
        "<b>Opciones de administrador:</b>\n\n"
        "/admin_recuento — Estadísticas avanzadas\n"
        "/admin_mensaje &lt;mensaje&gt; — Mensaje a todos los suscriptores únicos\n"
        "  • <code>#</code> → salto de línea\n"
        "  • <code> - </code> → lista con viñetas\n"
        "/admin_rafaga &lt;mes&gt;-&lt;día&gt; — Reenviar lecturas de la fecha indicada (ej. <code>/admin_rafaga 07-15</code>)",
        parse_mode=ParseMode.HTML,
    )


async def admin_stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    if not _is_admin(update, context):
        await update.effective_message.reply_text(
            f"Lo siento, {update.effective_user.first_name}, solo los administradores pueden ver las estadísticas avanzadas."
        )
        return

    container = get_container(context)
    stats = await container.stats.get_admin_stats()

    def _fmt_dt(val) -> str:
        return val.strftime("%Y/%m/%d %H:%M:%S UTC") if val is not None else "—"

    lines = [
        f"👥 <b>Suscriptores:</b> {stats.subscribers_total}",
        f"📚 <b>Suscripciones:</b> {stats.subscriptions_total}",
    ]
    for title, count in stats.subscriptions_by_material.items():
        lines.append(f"  • {escape_html(title)}: <b>{count}</b>")
    lines.extend(
        [
            f"🌐 <b>Sin zona horaria (por defecto):</b> {stats.timezone_skipped_total}",
            f"📨 <b>Enviados:</b> {stats.sent_total}",
            f"📝 <b>Cuestionarios:</b> {stats.quizzes_total}",
            f"📖 <b>Consultas Biblia:</b> {stats.bible_queries_total}",
            f"🎲 <b>Versículos aleatorios:</b> {stats.prophetic_queries_total}",
            f"🚪 <b>Bajas:</b> {stats.unsubscribed_total}",
            f"🆕 <b>Último registrado:</b> {_fmt_dt(stats.last_registered_at)}",
            f"📌 <b>Último suscrito:</b> {_fmt_dt(stats.last_subscribed_at)}",
            f"⏱️ <b>Último envío:</b> {_fmt_dt(container.delivery.last_send_at)}",
            f"🩺 <b>Último health check:</b> {_fmt_dt(container.stats.last_health_check_at)}",
            f"🗓️ <b>IANA tzdata:</b> {escape_html(stats.tzdata_version or 'desconocida')}",
        ]
    )
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def admin_message_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or not _is_admin(update, context):
        return
    raw = " ".join(context.args or []).strip()
    if not raw:
        await update.effective_message.reply_text("Uso: /admin_mensaje <texto del anuncio>")
        return

    formatted = format_admin_broadcast(raw)
    container = get_container(context)
    await update.effective_message.reply_text("⏳ Enviando mensaje global a los suscriptores...")
    report = await container.delivery.send_global_message(context.bot, formatted)
    await update.effective_message.reply_text(
        f"✅ Anuncio completado: enviados={report.sent}, bloqueados={report.deactivated}, fallidos={report.failed}."
    )


async def admin_burst_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or not _is_admin(update, context):
        return
    args = context.args or []
    if len(args) != 1 or "-" not in args[0]:
        await update.effective_message.reply_text("Uso: /admin_rafaga <mes>-<día> (ej. /admin_rafaga 07-15)")
        return

    try:
        month_s, day_s = args[0].split("-", 1)
        month, day = int(month_s), int(day_s)
        # Validate calendar date (2024 is leap year so 02-29 is allowed)
        date(2024, month, day)
    except ValueError:
        await update.effective_message.reply_text("Fecha inválida. Use formato <mes>-<día>, ej. 07-15.")
        return

    container = get_container(context)
    await update.effective_message.reply_text(f"⏳ Enviando ráfaga para {month:02d}-{day:02d}...")
    report = await container.delivery.send_burst(context.bot, month=month, day=day)
    await update.effective_message.reply_text(
        f"✅ Ráfaga completada: enviados={report.sent}, bloqueados={report.deactivated}, fallidos={report.failed}."
    )
