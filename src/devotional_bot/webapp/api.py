"""FastAPI backend for the official Telegram Mini App Settings UI."""

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from devotional_bot.bot.container import AppContainer
from devotional_bot.domain.catalog import available_materials, get_material_by_slug
from devotional_bot.domain.scheduling import format_hour_12h, resolve_timezone
from devotional_bot.domain.timezones import REGIONS, format_utc_offset, resolve_timezone_query
from devotional_bot.services.subscriptions import (
    DuplicateSubscriptionError,
    InvalidMaterialError,
    InvalidTimezoneError,
)
from devotional_bot.webapp.auth import (
    InitDataValidationError,
    TelegramWebAppUser,
    verify_telegram_init_data,
)
from devotional_bot.webapp.ip_timezone import IpTimezoneResolver

STATIC_DIR = Path(__file__).resolve().parent / "static"


class UpdateTimezoneRequest(BaseModel):
    time_zone: str | None = None
    skipped: bool = False


class CreateSubscriptionRequest(BaseModel):
    material_slug: str
    preferred_hour: int = Field(default=22, ge=0, le=23)
    preferred_minute: int = Field(default=0, ge=0, le=59)


class UpdateSubscriptionRequest(BaseModel):
    preferred_hour: int | None = Field(default=None, ge=0, le=23)
    preferred_minute: int = Field(default=0, ge=0, le=59)
    material_slug: str | None = None


def create_webapp(
    container: AppContainer,
    *,
    ip_resolver: IpTimezoneResolver | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Una Mirada de Fe y Esperanza — Telegram Mini App",
        version="4.0.0",
        docs_url="/api/docs" if container.settings.is_test else None,
        redoc_url=None,
    )

    resolver = ip_resolver or IpTimezoneResolver(
        geoip_db_path=container.settings.geoip_db_path,
        api_url_template=container.settings.ip_tz_api_url,
        timeout_seconds=container.settings.ip_tz_timeout_seconds,
    )

    async def get_current_user(request: Request) -> TelegramWebAppUser:
        x_telegram_init_data = request.headers.get("x-telegram-init-data")
        if x_telegram_init_data:
            try:
                return verify_telegram_init_data(
                    x_telegram_init_data,
                    bot_token=container.settings.bot_token,
                    max_age_seconds=container.settings.webapp_init_data_max_age_seconds,
                )
            except InitDataValidationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=str(exc),
                ) from exc

        # Dev-only browser preview bypass (strictly disabled unless ENVIRONMENT=test AND dev user set)
        if container.settings.is_test and container.settings.webapp_dev_user_id is not None:
            return TelegramWebAppUser(
                id=container.settings.webapp_dev_user_id,
                first_name="DevPreview",
            )

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Telegram-Init-Data header.",
        )

    async def _build_settings_payload(
        user: TelegramWebAppUser, request: Request
    ) -> dict[str, object]:
        subscriber = await container.subscriptions.get_subscriber(user.id)
        ip_tz = await resolver.resolve(
            x_forwarded_for=request.headers.get("x-forwarded-for"),
            x_real_ip=request.headers.get("x-real-ip"),
            peer_host=request.client.host if request.client else None,
        )

        # Auto-apply IP-detected timezone when subscriber has none configured yet
        if (
            subscriber is not None
            and subscriber.time_zone is None
            and not subscriber.timezone_skipped
            and ip_tz.time_zone is not None
        ):
            subscriber = await container.subscriptions.set_timezone(
                user.id, time_zone=ip_tz.time_zone, skipped=False
            )

        tz_name = subscriber.time_zone if subscriber else None
        tz_skipped = subscriber.timezone_skipped if subscriber else False
        effective_tz = resolve_timezone(
            tz_name,
            tz_skipped,
            default_skipped_tz=container.settings.default_skipped_timezone,
        )

        subscribed_titles: set[str] = set()
        subs_payload: list[dict[str, object]] = []
        if subscriber is not None:
            for sub in subscriber.subscriptions:
                subscribed_titles.add(sub.title)
                next_utc = (
                    sub.next_send_at_utc
                    if sub.next_send_at_utc.tzinfo is not None
                    else sub.next_send_at_utc.replace(tzinfo=UTC)
                )
                next_local = next_utc.astimezone(effective_tz)
                subs_payload.append(
                    {
                        "id": str(sub.id),
                        "title": sub.title,
                        "preferred_hour": sub.preferred_hour,
                        "preferred_minute": sub.preferred_minute,
                        "preferred_time_label": format_hour_12h(
                            sub.preferred_hour, sub.preferred_minute
                        ),
                        "content_day_offset": sub.content_day_offset,
                        "delivered_days": sub.delivered_days,
                        "next_send_at_utc": next_utc.isoformat(),
                        "next_send_local_label": next_local.strftime("%d/%m/%Y %H:%M"),
                    }
                )

        catalog_payload = [
            {
                "slug": mat.slug,
                "title": mat.title,
                "content_name": mat.content_name,
                "kind": mat.kind.value,
                "unit": mat.unit_singular_es,
                "image_url": f"/app/materials/{mat.image_filename}" if mat.image_filename else None,
                "subscribed": mat.title in subscribed_titles,
            }
            for mat in available_materials(include_studies=container.settings.enable_studies)
        ]

        return {
            "user": {
                "id": user.id,
                "first_name": user.first_name,
                "registered": subscriber is not None,
            },
            "timezone": {
                "time_zone": tz_name,
                "timezone_skipped": tz_skipped,
                "utc_offset": format_utc_offset(tz_name) if tz_name else None,
                "default_skipped_timezone": container.settings.default_skipped_timezone,
                "default_skipped_hour": container.settings.default_skipped_hour,
                "detected_from_ip": {
                    "time_zone": ip_tz.time_zone,
                    "utc_offset": ip_tz.utc_offset,
                    "source": ip_tz.source,
                },
            },
            "subscriptions": subs_payload,
            "catalog": catalog_payload,
        }

    @app.get("/")
    async def root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/app")

    @app.get("/health")
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "environment": container.settings.environment,
            "last_send_at": (
                container.delivery.last_send_at.isoformat()
                if container.delivery.last_send_at
                else None
            ),
            "timestamp_utc": datetime.now(UTC).isoformat(),
        }

    @app.get("/app")
    async def mini_app_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/app/logo")
    async def mini_app_logo() -> Response:
        # 1. Explicit local logo file in files/img/logo.{png,jpg,jpeg,webp,svg}
        img_dir = container.settings.content_folder / "img"
        for ext in ("png", "jpg", "jpeg", "webp", "svg"):
            candidate = img_dir / f"logo.{ext}"
            if candidate.is_file():
                return FileResponse(candidate)

        # 2. Bot's own Telegram profile photo (downloaded once at startup)
        if container.bot_logo_bytes:
            return Response(content=container.bot_logo_bytes, media_type="image/jpeg")

        # 3. Built-in ministry emblem SVG fallback
        return FileResponse(STATIC_DIR / "logo.svg", media_type="image/svg+xml")

    @app.get("/api/v1/timezone/detect")
    async def detect_timezone(request: Request) -> dict[str, object]:
        result = await resolver.resolve(
            x_forwarded_for=request.headers.get("x-forwarded-for"),
            x_real_ip=request.headers.get("x-real-ip"),
            peer_host=request.client.host if request.client else None,
        )
        return {
            "time_zone": result.time_zone,
            "utc_offset": result.utc_offset,
            "source": result.source,
        }

    @app.get("/api/v1/timezones")
    async def list_timezones(q: Annotated[str | None, Query()] = None) -> dict[str, object]:
        now_utc = datetime.now(UTC)
        match = resolve_timezone_query(q) if q else None
        regions_payload = [
            {
                "key": key,
                "label": region_label,
                "options": [
                    {
                        "iana": opt.iana,
                        "label": opt.label,
                        "utc_offset": format_utc_offset(opt.iana, now_utc),
                    }
                    for opt in opts
                ],
            }
            for key, (region_label, opts) in REGIONS.items()
        ]
        return {
            "match": (
                {"iana": match, "utc_offset": format_utc_offset(match, now_utc)}
                if match
                else None
            ),
            "regions": regions_payload,
        }

    @app.get("/api/v1/settings")
    async def get_settings_endpoint(
        request: Request,
        user: Annotated[TelegramWebAppUser, Depends(get_current_user)],
    ) -> dict[str, object]:
        return await _build_settings_payload(user, request)

    @app.put("/api/v1/timezone")
    async def update_timezone_endpoint(
        body: UpdateTimezoneRequest,
        request: Request,
        user: Annotated[TelegramWebAppUser, Depends(get_current_user)],
    ) -> dict[str, object]:
        try:
            await container.subscriptions.set_timezone(
                user.id,
                time_zone=body.time_zone,
                skipped=body.skipped,
            )
        except InvalidTimezoneError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        return await _build_settings_payload(user, request)

    @app.post("/api/v1/subscriptions", status_code=status.HTTP_201_CREATED)
    async def create_subscription_endpoint(
        body: CreateSubscriptionRequest,
        request: Request,
        user: Annotated[TelegramWebAppUser, Depends(get_current_user)],
    ) -> dict[str, object]:
        spec = get_material_by_slug(body.material_slug)
        if spec is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Material not found: {body.material_slug}",
            )

        # If subscriber doesn't exist yet, auto-initialize timezone from IP (or skipped fallback)
        existing_sub = await container.subscriptions.get_subscriber(user.id)
        auto_tz: str | None = None
        auto_skipped: bool | None = None
        if existing_sub is None:
            detected = await resolver.resolve(
                x_forwarded_for=request.headers.get("x-forwarded-for"),
                x_real_ip=request.headers.get("x-real-ip"),
                peer_host=request.client.host if request.client else None,
            )
            if detected.time_zone:
                auto_tz = detected.time_zone
                auto_skipped = False
            else:
                auto_skipped = True

        try:
            await container.subscriptions.add_subscription(
                user.id,
                title=spec.title,
                preferred_hour=body.preferred_hour,
                preferred_minute=body.preferred_minute,
                time_zone=auto_tz,
                timezone_skipped=auto_skipped,
            )
        except DuplicateSubscriptionError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ya está suscrito/a a este material.",
            ) from exc
        except (InvalidMaterialError, InvalidTimezoneError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

        return await _build_settings_payload(user, request)

    @app.patch("/api/v1/subscriptions/{subscription_id}")
    async def update_subscription_endpoint(
        subscription_id: uuid.UUID,
        body: UpdateSubscriptionRequest,
        request: Request,
        user: Annotated[TelegramWebAppUser, Depends(get_current_user)],
    ) -> dict[str, object]:
        updated = None
        try:
            if body.preferred_hour is not None:
                updated = await container.subscriptions.update_subscription_time(
                    user.id,
                    subscription_id,
                    preferred_hour=body.preferred_hour,
                    preferred_minute=body.preferred_minute,
                )
            if body.material_slug is not None:
                spec = get_material_by_slug(body.material_slug)
                if spec is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Material not found: {body.material_slug}",
                    )
                updated = await container.subscriptions.update_subscription_material(
                    user.id,
                    subscription_id,
                    new_title=spec.title,
                )
        except DuplicateSubscriptionError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ya está suscrito/a a este material.",
            ) from exc
        except InvalidTimezoneError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        if updated is None and (body.preferred_hour is not None or body.material_slug is not None):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Subscription not found.",
            )

        return await _build_settings_payload(user, request)

    @app.delete("/api/v1/subscriptions/{subscription_id}")
    async def delete_subscription_endpoint(
        subscription_id: uuid.UUID,
        request: Request,
        user: Annotated[TelegramWebAppUser, Depends(get_current_user)],
    ) -> dict[str, object]:
        deleted = await container.subscriptions.delete_subscription(user.id, subscription_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Subscription not found.",
            )
        return await _build_settings_payload(user, request)

    @app.delete("/api/v1/subscriber")
    async def delete_subscriber_endpoint(
        request: Request,
        user: Annotated[TelegramWebAppUser, Depends(get_current_user)],
    ) -> dict[str, object]:
        await container.subscriptions.delete_subscriber(user.id)
        return await _build_settings_payload(user, request)

    if STATIC_DIR.is_dir():
        app.mount("/app/static", StaticFiles(directory=str(STATIC_DIR)), name="webapp_static")

    materials_img_dir = container.settings.content_folder / "img" / "materials"
    if materials_img_dir.is_dir():
        app.mount(
            "/app/materials",
            StaticFiles(directory=str(materials_img_dir)),
            name="materials_images",
        )

    return app
