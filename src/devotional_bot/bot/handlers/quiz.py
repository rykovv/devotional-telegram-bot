"""Modernized /cuestionario handlers using InlineKeyboardMarkup and context.user_data."""

from __future__ import annotations

import uuid

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from devotional_bot.bot.container import get_container
from devotional_bot.bot.keyboards import build_quiz_options_keyboard
from devotional_bot.domain.catalog import QUIZ_SPECIFIERS, STUDY_BY_ACRONYM, extract_material_name
from devotional_bot.services.quiz import ActiveQuizState

ACTIVE_QUIZ_KEY = "active_quiz"

_QUIZ_USAGE = (
    "<b>Uso correcto:</b>\n\n"
    "<code>/cuestionario</code> — Cuestionario del día actual de su estudio\n"
    "<code>/cuestionario &lt;siglas&gt; día/capítulo &lt;número&gt;</code>, por ejemplo:\n"
    "  • <code>/cuestionario CS día 1</code>\n"
    "  • <code>/cuestionario CS capítulo 5</code>\n\n"
    "Cuestionarios disponibles: <b>El Conflicto de los Siglos</b> (siglas: <code>CS</code>)."
)


async def quiz_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    container = get_container(context)
    user = update.effective_user
    args = context.args or []

    study_subs = await container.subscriptions.get_study_subscriptions(user.id)

    # Independent quiz: /cuestionario CS día 1  OR  /cuestionario CS capítulo 5
    if len(args) > 0:
        if (
            len(args) != 3
            or args[0].upper() not in STUDY_BY_ACRONYM
            or args[1].lower() not in QUIZ_SPECIFIERS
            or not args[2].isdigit()
        ):
            await update.effective_message.reply_text(_QUIZ_USAGE, parse_mode=ParseMode.HTML)
            return

        spec = STUDY_BY_ACRONYM[args[0].upper()]
        matching = next((s for s in study_subs if s.title == spec.title), None)
        if matching is None:
            await update.effective_message.reply_text(
                f"{user.first_name}, usted no está suscrito/a al estudio del libro {spec.content_name}.\n\n"
                "¡Marque /start para suscribirse!"
            )
            return

        started = await container.quiz.start_independent_quiz(
            matching, specifier=args[1], number=int(args[2])
        )
        if started is None:
            await update.effective_message.reply_text(
                "Lo sentimos, no hay preguntas disponibles para ese día o capítulo."
            )
            return

        state, step = started
        if context.user_data is not None:
            context.user_data[ACTIVE_QUIZ_KEY] = state
        await update.effective_message.reply_text(
            step.text,
            parse_mode=ParseMode.HTML,
            reply_markup=build_quiz_options_keyboard(step.option_letters),
        )
        return

    # Interactive study quiz based on active study subscriptions
    if len(study_subs) == 0:
        await update.effective_message.reply_text(
            f"{user.first_name}, usted no está suscrito/a a ningún estudio. ¡Marque /start para explorar los materiales!"
        )
        return

    if len(study_subs) == 1:
        await _launch_subscription_quiz(update, context, study_subs[0].id)
        return

    rows = [
        [
            InlineKeyboardButton(
                f"📘 {extract_material_name(sub.title)} (día {sub.delivered_days + 1})",
                callback_data=f"quiz:select:{sub.id}",
            )
        ]
        for sub in study_subs
    ]
    await update.effective_message.reply_text(
        f"{user.first_name}, elija el estudio para iniciar el cuestionario:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def quiz_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or query.data is None or update.effective_user is None:
        return
    await query.answer()
    container = get_container(context)
    parts = query.data.split(":")

    if len(parts) >= 2 and parts[1] == "cancel":
        if context.user_data is not None:
            context.user_data.pop(ACTIVE_QUIZ_KEY, None)
        await query.edit_message_text("Cuestionario cancelado. Puede volver a intentarlo con /cuestionario.")
        return

    if len(parts) == 3 and parts[1] == "select":
        try:
            sub_id = uuid.UUID(parts[2])
        except ValueError:
            await query.edit_message_text("Estudio no válido.")
            return
        await _launch_subscription_quiz(update, context, sub_id, edit_existing=True)
        return

    if len(parts) == 3 and parts[1] == "ans":
        answer_letter = parts[2]
        state: ActiveQuizState | None = (
            context.user_data.get(ACTIVE_QUIZ_KEY) if context.user_data is not None else None
        )
        if state is None:
            await query.edit_message_text(
                "No hay ningún cuestionario activo. Marque /cuestionario para comenzar uno nuevo."
            )
            return

        step = await container.quiz.submit_answer(state, answer_letter)
        if step.finished:
            if context.user_data is not None:
                context.user_data.pop(ACTIVE_QUIZ_KEY, None)
            await query.edit_message_text(step.text, parse_mode=ParseMode.HTML)
        else:
            await query.edit_message_text(
                step.text,
                parse_mode=ParseMode.HTML,
                reply_markup=build_quiz_options_keyboard(step.option_letters),
            )


async def _launch_subscription_quiz(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    subscription_id: uuid.UUID,
    *,
    edit_existing: bool = False,
) -> None:
    container = get_container(context)
    user = update.effective_user
    if user is None:
        return

    study_subs = await container.subscriptions.get_study_subscriptions(user.id)
    subscription = next((s for s in study_subs if s.id == subscription_id), None)
    if subscription is None:
        msg = "No se encontró la suscripción de estudio seleccionada."
        if edit_existing and update.callback_query:
            await update.callback_query.edit_message_text(msg)
        elif update.effective_message:
            await update.effective_message.reply_text(msg)
        return

    started = await container.quiz.start_subscription_quiz(subscription)
    if started is None:
        msg = (
            "Lo sentimos, no hay ningún cuestionario para ese día. "
            f"Si cree que es un error, por favor repórtelo a {container.settings.support_contact}."
        )
        if edit_existing and update.callback_query:
            await update.callback_query.edit_message_text(msg)
        elif update.effective_message:
            await update.effective_message.reply_text(msg)
        return

    state, step = started
    if context.user_data is not None:
        context.user_data[ACTIVE_QUIZ_KEY] = state

    kb = build_quiz_options_keyboard(step.option_letters)
    if edit_existing and update.callback_query:
        await update.callback_query.edit_message_text(
            step.text, parse_mode=ParseMode.HTML, reply_markup=kb
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            step.text, parse_mode=ParseMode.HTML, reply_markup=kb
        )
