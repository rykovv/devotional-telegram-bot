"""Unified inline settings & onboarding handlers (/start, /ajustar, /estado, /baja, /cancelar).

Uses Telegram's native InlineKeyboardMarkup + CallbackQueryHandler (and optional WebAppInfo
button once Phase 4 is enabled). Removes GPS location requests completely; timezones are
configured via Region/City inline picker, free-text city/country search, or default fallback
(and automatic request-IP detection in Phase 4).
"""

from __future__ import annotations

import uuid
from datetime import UTC

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from devotional_bot.bot.container import get_container
from devotional_bot.bot.keyboards import (
    build_confirm_keyboard,
    build_hours_keyboard,
    build_materials_keyboard,
    build_region_cities_keyboard,
    build_regions_keyboard,
    build_settings_hub_keyboard,
    build_subscription_detail_keyboard,
)
from devotional_bot.db.models import Subscriber, Subscription
from devotional_bot.domain.catalog import get_material_by_slug, get_material_by_title
from devotional_bot.domain.formatting import escape_html
from devotional_bot.domain.scheduling import format_hour_12h, resolve_timezone
from devotional_bot.domain.timezones import REGIONS, format_utc_offset, resolve_timezone_query
from devotional_bot.services.subscriptions import DuplicateSubscriptionError, InvalidTimezoneError

DRAFT_KEY = "sub_draft"
AWAITING_TZ_FLOW_KEY = "awaiting_tz_flow"


def _clear_ephemeral_state(context: ContextTypes.DEFAULT_TYPE) -> None:
    if context.user_data is not None:
        context.user_data.pop(DRAFT_KEY, None)
        context.user_data.pop(AWAITING_TZ_FLOW_KEY, None)


def _format_subscription_line(
    sub: Subscription,
    *,
    subscriber: Subscriber,
    default_skipped_tz: str,
) -> str:
    spec = get_material_by_title(sub.title)
    unit = spec.unit_singular_es if spec else "lectura"
    tz = resolve_timezone(
        subscriber.time_zone,
        subscriber.timezone_skipped,
        default_skipped_tz=default_skipped_tz,
    )
    next_utc = (
        sub.next_send_at_utc
        if sub.next_send_at_utc.tzinfo is not None
        else sub.next_send_at_utc.replace(tzinfo=UTC)
    )
    next_local = next_utc.astimezone(tz)
    next_label = next_local.strftime("%d/%m %H:%M")

    if subscriber.timezone_skipped:
        when = f"10:00 pm Pacífico del día anterior (próximo: {next_label})"
    else:
        when = f"{format_hour_12h(sub.preferred_hour, sub.preferred_minute)} (próximo: {next_label})"
    return f"<b>{escape_html(sub.title)}</b> — 1 {unit} diario a las {when}"


def _format_timezone_label(subscriber: Subscriber) -> str:
    if subscriber.timezone_skipped or not subscriber.time_zone:
        return "Por defecto (10:00 pm Pacífico, día anterior)"
    return f"{subscriber.time_zone} ({format_utc_offset(subscriber.time_zone)})"


def _render_hub_text(
    first_name: str,
    subscriber: Subscriber,
    *,
    default_skipped_tz: str,
) -> str:
    lines = [
        f"⚙️ <b>Panel de suscripciones de {escape_html(first_name)}</b>",
        f"🌍 <b>Zona horaria:</b> {escape_html(_format_timezone_label(subscriber))}",
        "",
    ]
    if subscriber.has_subscriptions():
        lines.append("<b>Sus suscripciones activas:</b>")
        for idx, sub in enumerate(subscriber.subscriptions, start=1):
            lines.append(
                f"{idx}. {_format_subscription_line(sub, subscriber=subscriber, default_skipped_tz=default_skipped_tz)}"
            )
        lines.append("\nSeleccione una suscripción para editarla o elija una acción:")
    else:
        lines.append("Todavía no tiene suscripciones activas. Pulse <b>➕ Nueva suscripción</b> para empezar.")
    return "\n".join(lines)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    _clear_ephemeral_state(context)
    container = get_container(context)
    user = update.effective_user
    subscriber = await container.subscriptions.get_subscriber(user.id)

    if subscriber is None:
        text = (
            f"¡Hola, {escape_html(user.first_name)}! Soy el bot del ministerio digital "
            "<b>Una Mirada de Fe y Esperanza</b>.\n\n"
            "Mi función es enviar devocionales y lecturas espirituales cada día a su hora preferida, "
            "ajustándose automáticamente al cambio de horario (verano/invierno) en cualquier país.\n\n"
            "<b>Paso 1 de 3 — Elija su zona horaria:</b>\n"
            "Seleccione su región abajo o escriba el nombre de su ciudad/país (no se solicita GPS)."
        )
        await update.effective_message.reply_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=build_regions_keyboard(
                flow="onboard",
                show_back=False,
                webapp_url=container.settings.webapp_url,
            ),
        )
        return

    text = _render_hub_text(
        user.first_name,
        subscriber,
        default_skipped_tz=container.settings.default_skipped_timezone,
    )
    await update.effective_message.reply_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=build_settings_hub_keyboard(
            subscriber, webapp_url=container.settings.webapp_url
        ),
    )


async def adjust_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    _clear_ephemeral_state(context)
    container = get_container(context)
    user = update.effective_user
    subscriber = await container.subscriptions.get_subscriber(user.id)

    if subscriber is None or not subscriber.has_subscriptions():
        await update.effective_message.reply_text(
            "Lo siento, primero debe suscribirse para poder hacer ajustes.\n\n"
            "Marque /start para suscribirse."
        )
        return

    text = _render_hub_text(
        user.first_name,
        subscriber,
        default_skipped_tz=container.settings.default_skipped_timezone,
    )
    await update.effective_message.reply_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=build_settings_hub_keyboard(
            subscriber, webapp_url=container.settings.webapp_url
        ),
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    container = get_container(context)
    user = update.effective_user
    subscriber = await container.subscriptions.get_subscriber(user.id)

    if subscriber is None or not subscriber.has_subscriptions():
        await update.effective_message.reply_text(
            "Lo siento, primero debe suscribirse para ver su estado.\n\n"
            "Marque /start para suscribirse."
        )
        return

    lines = [
        "📋 <b>Estado de sus suscripciones</b>",
        f"🌍 <b>Zona horaria:</b> {escape_html(_format_timezone_label(subscriber))}",
        "",
    ]
    for idx, sub in enumerate(subscriber.subscriptions, start=1):
        lines.append(
            f"{idx}. {_format_subscription_line(sub, subscriber=subscriber, default_skipped_tz=container.settings.default_skipped_timezone)}"
        )

    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("⚙️ Ajustar preferencias", callback_data="cfg:hub")]]
    )
    await update.effective_message.reply_text(
        "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=kb
    )


async def unsubscribe_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message is None or update.effective_user is None:
        return
    container = get_container(context)
    user = update.effective_user

    if not await container.subscriptions.subscriber_exists(user.id):
        await update.effective_message.reply_text(
            f"{user.first_name}, no tengo ninguna suscripción activa ni datos guardados acerca de usted."
        )
        return

    await update.effective_message.reply_text(
        f"{escape_html(user.first_name)}, me da mucha lástima que se vaya...\n\n"
        "Puede escribirnos marcando /contacto si hay algo que podamos mejorar.\n\n"
        "¿Está completamente seguro/a de eliminar <b>todas</b> sus suscripciones?",
        parse_mode=ParseMode.HTML,
        reply_markup=build_confirm_keyboard(
            confirm_callback="cfg:unsub_all:yes",
            cancel_callback="cfg:unsub_all:no",
            confirm_label="🗑️ Sí, darme de baja",
            cancel_label="↩️ No, quedarme",
        ),
    )


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    _clear_ephemeral_state(context)
    if update.effective_message is not None:
        await update.effective_message.reply_text(
            "Operación cancelada. Ningún cambio pendiente ha sido guardado."
        )


async def timezone_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle free-text city/country/IANA input only when user tapped 'Escribir mi ciudad o país'."""
    if (
        update.effective_message is None
        or update.effective_user is None
        or not update.effective_message.text
        or context.user_data is None
    ):
        return

    flow = context.user_data.get(AWAITING_TZ_FLOW_KEY)
    if not flow:
        return

    container = get_container(context)
    user = update.effective_user
    query_text = update.effective_message.text.strip()
    resolved = resolve_timezone_query(query_text)

    if resolved is None:
        await update.effective_message.reply_text(
            f"No pude reconocer la zona horaria para <b>{escape_html(query_text)}</b>.\n\n"
            "Intente escribir el nombre de una ciudad o país (por ejemplo: <i>Madrid</i>, <i>Bogotá</i>, "
            "<i>Ciudad de México</i>, <i>Los Ángeles</i>, <i>Buenos Aires</i>, <i>Lima</i>) o elija una región abajo:",
            parse_mode=ParseMode.HTML,
            reply_markup=build_regions_keyboard(flow=flow, show_back=(flow == "hub")),
        )
        return

    context.user_data.pop(AWAITING_TZ_FLOW_KEY, None)
    await container.subscriptions.set_timezone(user.id, time_zone=resolved, skipped=False)
    offset_str = format_utc_offset(resolved)

    if flow == "onboard":
        await update.effective_message.reply_text(
            f"✅ Zona horaria configurada: <b>{escape_html(resolved)}</b> ({offset_str}).\n\n"
            "<b>Paso 2 de 3 — ¿A qué hora desea recibir el material?</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_hours_keyboard(
                callback_prefix="cfg:add_hr",
                back_callback="cfg:tz:regions:onboard",
            ),
        )
    else:
        subscriber = await container.subscriptions.get_subscriber(user.id)
        if subscriber is not None:
            text = (
                f"✅ Zona horaria actualizada a <b>{escape_html(resolved)}</b> ({offset_str}). "
                "Todas sus suscripciones fueron recalculadas automáticamente.\n\n"
                + _render_hub_text(
                    user.first_name,
                    subscriber,
                    default_skipped_tz=container.settings.default_skipped_timezone,
                )
            )
            await update.effective_message.reply_text(
                text,
                parse_mode=ParseMode.HTML,
                reply_markup=build_settings_hub_keyboard(
                    subscriber, webapp_url=container.settings.webapp_url
                ),
            )


async def settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or query.data is None or update.effective_user is None:
        return
    await query.answer()

    container = get_container(context)
    user = update.effective_user
    parts = query.data.split(":")

    # cfg:hub -> show settings hub
    if query.data == "cfg:hub":
        _clear_ephemeral_state(context)
        subscriber = await container.subscriptions.get_subscriber(user.id)
        if subscriber is None:
            await query.edit_message_text(
                "Primero elija su zona horaria:",
                reply_markup=build_regions_keyboard(flow="onboard", show_back=False),
            )
            return
        await query.edit_message_text(
            _render_hub_text(
                user.first_name,
                subscriber,
                default_skipped_tz=container.settings.default_skipped_timezone,
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=build_settings_hub_keyboard(
                subscriber, webapp_url=container.settings.webapp_url
            ),
        )
        return

    # Timezone flows: cfg:tz:<action>:<flow>[:...]
    if len(parts) >= 4 and parts[1] == "tz":
        action = parts[2]
        flow = parts[3]

        if action == "regions":
            if context.user_data is not None:
                context.user_data.pop(AWAITING_TZ_FLOW_KEY, None)
            await query.edit_message_text(
                "🌍 <b>Seleccione su región o escriba su ciudad/país:</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=build_regions_keyboard(flow=flow, show_back=(flow == "hub")),
            )
            return

        if action == "reg" and len(parts) == 5:
            region_key = parts[4]
            if region_key not in REGIONS:
                return
            region_label, _ = REGIONS[region_key]
            await query.edit_message_text(
                f"{region_label}\n\nSeleccione su ciudad o zona horaria:",
                reply_markup=build_region_cities_keyboard(region_key, flow=flow),
            )
            return

        if action == "type":
            if context.user_data is not None:
                context.user_data[AWAITING_TZ_FLOW_KEY] = flow
            await query.edit_message_text(
                "⌨️ Escriba el nombre de su <b>ciudad</b>, <b>país</b> o zona horaria IANA "
                "(por ejemplo: <i>Madrid</i>, <i>Ciudad de México</i>, <i>Bogotá</i>, <i>Los Ángeles</i>, <i>Asia/Kolkata</i>).\n\n"
                "Marque /cancelar para cancelar.",
                parse_mode=ParseMode.HTML,
            )
            return

        if action == "pick" and len(parts) == 6:
            region_key = parts[4]
            try:
                opt_idx = int(parts[5])
                tz_opt = REGIONS[region_key][1][opt_idx]
            except (KeyError, ValueError, IndexError):
                return
            await container.subscriptions.set_timezone(user.id, time_zone=tz_opt.iana, skipped=False)
            offset_str = format_utc_offset(tz_opt.iana)
            if flow == "onboard":
                await query.edit_message_text(
                    f"✅ Zona horaria guardada: <b>{escape_html(tz_opt.label)}</b> ({offset_str}).\n\n"
                    "<b>Paso 2 de 3 — ¿A qué hora desea recibir el material?</b>",
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_hours_keyboard(
                        callback_prefix="cfg:add_hr",
                        back_callback="cfg:tz:regions:onboard",
                    ),
                )
            else:
                subscriber = await container.subscriptions.get_subscriber(user.id)
                if subscriber is not None:
                    await query.edit_message_text(
                        f"✅ Zona horaria actualizada a <b>{escape_html(tz_opt.label)}</b> ({offset_str}).\n\n"
                        + _render_hub_text(
                            user.first_name,
                            subscriber,
                            default_skipped_tz=container.settings.default_skipped_timezone,
                        ),
                        parse_mode=ParseMode.HTML,
                        reply_markup=build_settings_hub_keyboard(
                            subscriber, webapp_url=container.settings.webapp_url
                        ),
                    )
            return

        if action == "skip":
            subscriber = await container.subscriptions.set_timezone(user.id, skipped=True)
            if flow == "onboard":
                if context.user_data is not None:
                    context.user_data[DRAFT_KEY] = {"hour": container.settings.default_skipped_hour}
                subscribed = {s.title for s in subscriber.subscriptions}
                await query.edit_message_text(
                    "✅ Recibirá sus lecturas a las <b>10:00 pm Pacífico del día anterior</b>.\n\n"
                    "<b>Paso final — ¿Qué material desea recibir?</b>",
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_materials_keyboard(
                        callback_prefix="cfg:add_mat",
                        subscribed_titles=subscribed,
                        include_studies=container.settings.enable_studies,
                        back_callback="cfg:tz:regions:onboard",
                    ),
                )
            else:
                await query.edit_message_text(
                    "✅ Zona horaria restablecida al horario por defecto (10:00 pm Pacífico, día anterior).\n\n"
                    + _render_hub_text(
                        user.first_name,
                        subscriber,
                        default_skipped_tz=container.settings.default_skipped_timezone,
                    ),
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_settings_hub_keyboard(
                        subscriber, webapp_url=container.settings.webapp_url
                    ),
                )
            return

    # Add new subscription: cfg:add -> choose hour (or straight to material if skipped)
    if query.data == "cfg:add":
        subscriber = await container.subscriptions.get_subscriber(user.id)
        if subscriber is None:
            await query.edit_message_text(
                "Primero elija su zona horaria:",
                reply_markup=build_regions_keyboard(flow="onboard", show_back=False),
            )
            return
        if subscriber.timezone_skipped:
            if context.user_data is not None:
                context.user_data[DRAFT_KEY] = {"hour": container.settings.default_skipped_hour}
            subscribed = {s.title for s in subscriber.subscriptions}
            await query.edit_message_text(
                "📚 <b>Elija el material para su nueva suscripción:</b>\n"
                "(Se enviará a las 10:00 pm Pacífico del día anterior)",
                parse_mode=ParseMode.HTML,
                reply_markup=build_materials_keyboard(
                    callback_prefix="cfg:add_mat",
                    subscribed_titles=subscribed,
                    include_studies=container.settings.enable_studies,
                    back_callback="cfg:hub",
                ),
            )
        else:
            await query.edit_message_text(
                f"🕒 <b>¿A qué hora desea recibir esta nueva lectura?</b>\n"
                f"Zona horaria: <b>{escape_html(_format_timezone_label(subscriber))}</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=build_hours_keyboard(
                    callback_prefix="cfg:add_hr",
                    back_callback="cfg:hub",
                ),
            )
        return

    # Hour picked for new subscription: cfg:add_hr:<hour>
    if len(parts) == 3 and parts[1] == "add_hr":
        try:
            hour = int(parts[2])
        except ValueError:
            return
        if context.user_data is not None:
            context.user_data[DRAFT_KEY] = {"hour": hour}
        subscriber = await container.subscriptions.get_subscriber(user.id)
        subscribed = {s.title for s in subscriber.subscriptions} if subscriber else set()
        await query.edit_message_text(
            f"🕒 Hora seleccionada: <b>{format_hour_12h(hour)}</b>\n\n"
            "📚 <b>Ahora elija el material que desea recibir:</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_materials_keyboard(
                callback_prefix="cfg:add_mat",
                subscribed_titles=subscribed,
                include_studies=container.settings.enable_studies,
                back_callback="cfg:add",
            ),
        )
        return

    # Material picked for new subscription: cfg:add_mat:<slug>
    if len(parts) == 3 and parts[1] == "add_mat":
        spec = get_material_by_slug(parts[2])
        if spec is None:
            return
        draft = context.user_data.get(DRAFT_KEY, {}) if context.user_data is not None else {}
        hour = int(draft.get("hour", container.settings.default_skipped_hour))
        try:
            await container.subscriptions.add_subscription(
                user.id,
                title=spec.title,
                preferred_hour=hour,
            )
        except DuplicateSubscriptionError:
            await query.answer("Ya está suscrito/a a este material.", show_alert=True)
            return

        _clear_ephemeral_state(context)
        subscriber = await container.subscriptions.get_subscriber(user.id)
        if subscriber is not None:
            await query.edit_message_text(
                f"🎉 <b>¡Suscripción activada!</b> ({escape_html(spec.title)})\n\n"
                + _render_hub_text(
                    user.first_name,
                    subscriber,
                    default_skipped_tz=container.settings.default_skipped_timezone,
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=build_settings_hub_keyboard(
                    subscriber, webapp_url=container.settings.webapp_url
                ),
            )
        return

    # View / edit single subscription: cfg:sub:<uuid>
    if len(parts) == 3 and parts[1] == "sub":
        sub_uuid = _parse_uuid(parts[2])
        subscriber = await container.subscriptions.get_subscriber(user.id)
        if sub_uuid is None or subscriber is None:
            return
        sub = next((s for s in subscriber.subscriptions if s.id == sub_uuid), None)
        if sub is None:
            await query.edit_message_text("La suscripción ya no existe.")
            return
        line = _format_subscription_line(
            sub,
            subscriber=subscriber,
            default_skipped_tz=container.settings.default_skipped_timezone,
        )
        await query.edit_message_text(
            f"📖 <b>Detalle de suscripción</b>\n\n{line}\n\n¿Qué desea cambiar?",
            parse_mode=ParseMode.HTML,
            reply_markup=build_subscription_detail_keyboard(
                sub, timezone_skipped=subscriber.timezone_skipped
            ),
        )
        return

    # Edit hour picker: cfg:edit_hr:<uuid>
    if len(parts) == 3 and parts[1] == "edit_hr":
        sub_id = parts[2]
        await query.edit_message_text(
            "🕒 <b>Seleccione la nueva hora de envío:</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_hours_keyboard(
                callback_prefix=f"cfg:set_hr:{sub_id}",
                back_callback=f"cfg:sub:{sub_id}",
            ),
        )
        return

    # Save edited hour: cfg:set_hr:<uuid>:<hour>
    if len(parts) == 4 and parts[1] == "set_hr":
        sub_uuid = _parse_uuid(parts[2])
        try:
            new_hour = int(parts[3])
        except ValueError:
            return
        if sub_uuid is None:
            return
        try:
            updated = await container.subscriptions.update_subscription_time(
                user.id, sub_uuid, preferred_hour=new_hour
            )
        except InvalidTimezoneError:
            await query.answer("Configure primero su zona horaria.", show_alert=True)
            return
        if updated is None:
            return
        subscriber = await container.subscriptions.get_subscriber(user.id)
        if subscriber is not None:
            await query.edit_message_text(
                f"✅ Hora actualizada a <b>{format_hour_12h(new_hour)}</b>.\n\n"
                + _render_hub_text(
                    user.first_name,
                    subscriber,
                    default_skipped_tz=container.settings.default_skipped_timezone,
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=build_settings_hub_keyboard(
                    subscriber, webapp_url=container.settings.webapp_url
                ),
            )
        return

    # Edit material picker: cfg:edit_mat:<uuid>
    if len(parts) == 3 and parts[1] == "edit_mat":
        sub_id = parts[2]
        subscriber = await container.subscriptions.get_subscriber(user.id)
        subscribed = {s.title for s in subscriber.subscriptions} if subscriber else set()
        await query.edit_message_text(
            "📚 <b>Seleccione el nuevo material:</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_materials_keyboard(
                callback_prefix=f"cfg:set_mat:{sub_id}",
                subscribed_titles=subscribed,
                include_studies=container.settings.enable_studies,
                back_callback=f"cfg:sub:{sub_id}",
            ),
        )
        return

    # Save edited material: cfg:set_mat:<uuid>:<slug>
    if len(parts) == 4 and parts[1] == "set_mat":
        sub_uuid = _parse_uuid(parts[2])
        spec = get_material_by_slug(parts[3])
        if sub_uuid is None or spec is None:
            return
        try:
            await container.subscriptions.update_subscription_material(
                user.id, sub_uuid, new_title=spec.title
            )
        except DuplicateSubscriptionError:
            await query.answer("Ya está suscrito/a a este material.", show_alert=True)
            return
        subscriber = await container.subscriptions.get_subscriber(user.id)
        if subscriber is not None:
            await query.edit_message_text(
                f"✅ Material actualizado a <b>{escape_html(spec.title)}</b>.\n\n"
                + _render_hub_text(
                    user.first_name,
                    subscriber,
                    default_skipped_tz=container.settings.default_skipped_timezone,
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=build_settings_hub_keyboard(
                    subscriber, webapp_url=container.settings.webapp_url
                ),
            )
        return

    # Confirm delete single subscription: cfg:del_sub:<uuid>
    if len(parts) == 3 and parts[1] == "del_sub":
        sub_id = parts[2]
        await query.edit_message_text(
            "¿Está seguro/a de que desea eliminar esta suscripción?",
            reply_markup=build_confirm_keyboard(
                confirm_callback=f"cfg:del_sub_ok:{sub_id}",
                cancel_callback=f"cfg:sub:{sub_id}",
                confirm_label="🗑️ Sí, eliminar",
                cancel_label="↩️ Cancelar",
            ),
        )
        return

    if len(parts) == 3 and parts[1] == "del_sub_ok":
        sub_uuid = _parse_uuid(parts[2])
        if sub_uuid is None:
            return
        await container.subscriptions.delete_subscription(user.id, sub_uuid)
        subscriber = await container.subscriptions.get_subscriber(user.id)
        if subscriber is not None:
            await query.edit_message_text(
                "✅ Suscripción eliminada.\n\n"
                + _render_hub_text(
                    user.first_name,
                    subscriber,
                    default_skipped_tz=container.settings.default_skipped_timezone,
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=build_settings_hub_keyboard(
                    subscriber, webapp_url=container.settings.webapp_url
                ),
            )
        return

    # Unsubscribe all flow
    if query.data == "cfg:unsub_all":
        await query.edit_message_text(
            "¿Está completamente seguro/a de eliminar <b>todas</b> sus suscripciones y datos?",
            parse_mode=ParseMode.HTML,
            reply_markup=build_confirm_keyboard(
                confirm_callback="cfg:unsub_all:yes",
                cancel_callback="cfg:hub",
                confirm_label="🗑️ Sí, darme de baja",
                cancel_label="↩️ Volver",
            ),
        )
        return

    if query.data == "cfg:unsub_all:yes":
        await container.subscriptions.delete_subscriber(user.id)
        _clear_ephemeral_state(context)
        await query.edit_message_text(
            "De acuerdo. Todas sus suscripciones han sido eliminadas.\n\n"
            "¡Espero que vuelva pronto! Puede suscribirse de nuevo en cualquier momento con /start."
        )
        return

    if query.data == "cfg:unsub_all:no":
        await query.edit_message_text(
            "¡Me alegra saber su cambio de opinión! Si necesita algo más, marque /ayuda o /ajustar."
        )


def _parse_uuid(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None
