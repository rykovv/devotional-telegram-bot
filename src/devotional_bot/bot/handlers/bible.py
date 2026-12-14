"""Stateless Bible lookup (/biblia) and random verse (/versiculo) handlers."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from devotional_bot.bot.container import get_container
from devotional_bot.domain.formatting import split_html_message

_BIBLE_USAGE = (
    "<b>El uso correcto:</b>\n\n"
    "<code>/biblia Génesis 1</code> (capítulo completo)\n"
    "<code>/biblia Isaías 40:31</code> (un versículo)\n"
    "<code>/biblia 1 Corintios 1:1-6</code> (secuencia continua)\n"
    "<code>/biblia Apocalipsis 14:1-7,12</code> (secuencias discontinuas)"
)


async def bible_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None:
        return
    container = get_container(context)
    raw_ref = " ".join(context.args or []).strip()

    result = None
    if raw_ref:
        result = await container.content.compose_bible(raw_ref, header_ref=True, record_stat=True)

    text = result if result is not None else _BIBLE_USAGE
    for chunk in split_html_message(text):
        await update.effective_message.reply_text(chunk, parse_mode=ParseMode.HTML)


async def prophetic_verse_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None:
        return
    container = get_container(context)
    verse_text = await container.content.compose_prophetic_verse(record_stat=True)
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("🔄 Otro versículo", callback_data="bible:random")]]
    )
    await update.effective_message.reply_text(verse_text, reply_markup=kb)


async def prophetic_verse_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None:
        return
    await query.answer()
    container = get_container(context)
    verse_text = await container.content.compose_prophetic_verse(record_stat=True)
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("🔄 Otro versículo", callback_data="bible:random")]]
    )
    await query.edit_message_text(verse_text, reply_markup=kb)
