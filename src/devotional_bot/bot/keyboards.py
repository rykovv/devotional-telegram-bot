"""InlineKeyboardMarkup builders for official native Telegram Bot UI."""

from __future__ import annotations

from datetime import UTC, datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from devotional_bot.db.models import Subscriber, Subscription
from devotional_bot.domain.catalog import MaterialSpec, available_materials
from devotional_bot.domain.scheduling import format_hour_short
from devotional_bot.domain.timezones import REGIONS, format_utc_offset


def build_settings_hub_keyboard(
    subscriber: Subscriber,
    *,
    webapp_url: str | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    if webapp_url:
        rows.append(
            [
                InlineKeyboardButton(
                    "🌐 Abrir panel de ajustes (Mini App)",
                    web_app=WebAppInfo(url=webapp_url),
                )
            ]
        )

    for idx, sub in enumerate(subscriber.subscriptions, start=1):
        hour_lbl = "10pm PST/PDT" if subscriber.timezone_skipped else format_hour_short(sub.preferred_hour)
        short_title = sub.title.split(":", 1)[-1].strip()
        rows.append(
            [
                InlineKeyboardButton(
                    f"📖 {idx}. {short_title[:28]} ({hour_lbl})",
                    callback_data=f"cfg:sub:{sub.id}",
                )
            ]
        )

    rows.append([InlineKeyboardButton("➕ Nueva suscripción", callback_data="cfg:add")])
    rows.append([InlineKeyboardButton("🌍 Cambiar zona horaria", callback_data="cfg:tz:regions:hub")])
    if subscriber.has_subscriptions():
        rows.append([InlineKeyboardButton("🗑️ Darme de baja de todo", callback_data="cfg:unsub_all")])

    return InlineKeyboardMarkup(rows)


def build_subscription_detail_keyboard(
    subscription: Subscription,
    *,
    timezone_skipped: bool,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if not timezone_skipped:
        rows.append(
            [
                InlineKeyboardButton(
                    "🕒 Cambiar hora de envío",
                    callback_data=f"cfg:edit_hr:{subscription.id}",
                )
            ]
        )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    "🌍 Configurar zona horaria para elegir hora",
                    callback_data="cfg:tz:regions:hub",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                "📚 Cambiar material",
                callback_data=f"cfg:edit_mat:{subscription.id}",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                "🗑️ Eliminar esta suscripción",
                callback_data=f"cfg:del_sub:{subscription.id}",
            )
        ]
    )
    rows.append([InlineKeyboardButton("⬅️ Volver a mis suscripciones", callback_data="cfg:hub")])
    return InlineKeyboardMarkup(rows)


def build_regions_keyboard(
    *,
    flow: str,
    show_back: bool = False,
    webapp_url: str | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if webapp_url:
        rows.append(
            [
                InlineKeyboardButton(
                    "🌐 Configurar en Mini App (detección automática)",
                    web_app=WebAppInfo(url=webapp_url),
                )
            ]
        )
    for region_key, (label, _) in REGIONS.items():
        rows.append(
            [
                InlineKeyboardButton(
                    label,
                    callback_data=f"cfg:tz:reg:{flow}:{region_key}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                "⌨️ Escribir mi ciudad o país",
                callback_data=f"cfg:tz:type:{flow}",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                "⏭️ Saltar (10:00 pm Pacífico, día anterior)",
                callback_data=f"cfg:tz:skip:{flow}",
            )
        ]
    )
    if show_back:
        rows.append([InlineKeyboardButton("⬅️ Volver", callback_data="cfg:hub")])
    return InlineKeyboardMarkup(rows)


def build_region_cities_keyboard(
    region_key: str,
    *,
    flow: str,
    now_utc: datetime | None = None,
) -> InlineKeyboardMarkup:
    ts = now_utc or datetime.now(UTC)
    _, options = REGIONS[region_key]
    rows: list[list[InlineKeyboardButton]] = []
    for idx, opt in enumerate(options):
        offset_str = format_utc_offset(opt.iana, ts)
        rows.append(
            [
                InlineKeyboardButton(
                    f"{opt.label} ({offset_str})",
                    callback_data=f"cfg:tz:pick:{flow}:{region_key}:{idx}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                "⬅️ Volver a regiones",
                callback_data=f"cfg:tz:regions:{flow}",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def build_hours_keyboard(
    *,
    callback_prefix: str,
    back_callback: str,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    # 24 hours arranged cleanly: 12am..11am, then 12pm..11pm (4 per row)
    for row_start in range(0, 24, 4):
        row = [
            InlineKeyboardButton(
                format_hour_short(hour),
                callback_data=f"{callback_prefix}:{hour}",
            )
            for hour in range(row_start, row_start + 4)
        ]
        rows.append(row)
    rows.append([InlineKeyboardButton("⬅️ Volver", callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


def build_materials_keyboard(
    *,
    callback_prefix: str,
    subscribed_titles: set[str],
    include_studies: bool,
    back_callback: str | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    materials: list[MaterialSpec] = available_materials(include_studies=include_studies)
    for mat in materials:
        prefix = "✅ " if mat.title in subscribed_titles else "📖 "
        rows.append(
            [
                InlineKeyboardButton(
                    f"{prefix}{mat.title}",
                    callback_data=f"{callback_prefix}:{mat.slug}",
                )
            ]
        )
    if back_callback:
        rows.append([InlineKeyboardButton("⬅️ Volver", callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


def build_confirm_keyboard(
    *,
    confirm_callback: str,
    cancel_callback: str,
    confirm_label: str = "✅ Sí, confirmar",
    cancel_label: str = "❌ No, cancelar",
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(confirm_label, callback_data=confirm_callback),
                InlineKeyboardButton(cancel_label, callback_data=cancel_callback),
            ]
        ]
    )


def build_quiz_options_keyboard(option_letters: list[str]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for idx in range(0, len(option_letters), 2):
        row = [
            InlineKeyboardButton(
                letter.upper(),
                callback_data=f"quiz:ans:{letter}",
            )
            for letter in option_letters[idx : idx + 2]
        ]
        rows.append(row)
    rows.append([InlineKeyboardButton("❌ Terminar cuestionario", callback_data="quiz:cancel")])
    return InlineKeyboardMarkup(rows)
