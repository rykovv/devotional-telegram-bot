"""End-to-end FastAPI Mini App integration tests."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from tests.unit.test_webapp_auth_and_ip import make_signed_init_data

from devotional_bot.bot.container import AppContainer
from devotional_bot.config import Settings
from devotional_bot.services.content import ContentService
from devotional_bot.services.delivery import DeliveryService
from devotional_bot.services.quiz import QuizService
from devotional_bot.services.stats import StatsService
from devotional_bot.services.subscriptions import SubscriptionService
from devotional_bot.webapp.api import create_webapp
from devotional_bot.webapp.ip_timezone import IpTimezoneResolver, IpTimezoneResult


class StubIpResolver(IpTimezoneResolver):
    def __init__(self, detected_tz: str | None) -> None:
        super().__init__(api_url_template="")
        self._detected_tz = detected_tz

    async def resolve(
        self,
        *,
        x_forwarded_for: str | None = None,
        x_real_ip: str | None = None,
        peer_host: str | None = None,
    ) -> IpTimezoneResult:
        if self._detected_tz:
            return IpTimezoneResult(
                client_ip="8.8.8.8",
                time_zone=self._detected_tz,
                utc_offset="UTC+01:00",
                source="ip_api",
            )
        return IpTimezoneResult(
            client_ip="127.0.0.1",
            time_zone=None,
            utc_offset=None,
            source="private_ip",
        )


@pytest.mark.asyncio
async def test_webapp_full_settings_crud_and_auth(
    db_engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    content_svc = ContentService(session_factory)
    container = AppContainer(
        settings=test_settings,
        engine=db_engine,
        session_factory=session_factory,
        subscriptions=SubscriptionService(session_factory, test_settings),
        content=content_svc,
        delivery=DeliveryService(session_factory, content_svc, test_settings),
        quiz=QuizService(session_factory),
        stats=StatsService(session_factory, include_studies=test_settings.enable_studies),
    )
    app = create_webapp(container, ip_resolver=StubIpResolver("Europe/Madrid"))
    transport = httpx.ASGITransport(app=app)

    init_data = make_signed_init_data(
        bot_token=test_settings.bot_token,
        user={"id": 888001, "first_name": "Carlos"},
    )
    auth_headers = {"X-Telegram-Init-Data": init_data}

    async with httpx.AsyncClient(transport=transport, base_url="https://bot.test") as client:
        # 1. Health & HTML Mini App shell
        health_res = await client.get("/health")
        assert health_res.status_code == 200
        assert health_res.json()["status"] == "ok"

        app_res = await client.get("/app")
        assert app_res.status_code == 200
        assert "telegram-web-app.js" in app_res.text
        assert "/app/logo" in app_res.text

        logo_res = await client.get("/app/logo")
        assert logo_res.status_code == 200
        assert logo_res.headers["content-type"].startswith("image/")

        # 2. Unauthenticated API request must return 401
        unauth = await client.get("/api/v1/settings")
        assert unauth.status_code == 401

        # 3. Authenticated GET /api/v1/settings includes IP-detected timezone & catalog
        res = await client.get("/api/v1/settings", headers=auth_headers)
        assert res.status_code == 200
        body = res.json()
        assert body["user"]["first_name"] == "Carlos"
        assert body["timezone"]["detected_from_ip"]["time_zone"] == "Europe/Madrid"
        assert len(body["catalog"]) >= 5

        # 4. POST /api/v1/subscriptions auto-initializes subscriber timezone from IP!
        create_res = await client.post(
            "/api/v1/subscriptions",
            headers=auth_headers,
            json={"material_slug": "maranata", "preferred_hour": 7},
        )
        assert create_res.status_code == 201
        created_state = create_res.json()
        assert created_state["timezone"]["time_zone"] == "Europe/Madrid"
        assert len(created_state["subscriptions"]) == 1
        sub_id = created_state["subscriptions"][0]["id"]
        assert created_state["subscriptions"][0]["preferred_hour"] == 7

        # 5. Duplicate subscription returns 409 Conflict
        dup_res = await client.post(
            "/api/v1/subscriptions",
            headers=auth_headers,
            json={"material_slug": "maranata", "preferred_hour": 9},
        )
        assert dup_res.status_code == 409

        # 6. PATCH updates delivery hour
        patch_res = await client.patch(
            f"/api/v1/subscriptions/{sub_id}",
            headers=auth_headers,
            json={"preferred_hour": 12},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["subscriptions"][0]["preferred_hour"] == 12
        assert patch_res.json()["subscriptions"][0]["preferred_time_label"] == "12:00 pm"

        # 7. PUT /api/v1/timezone switches timezone across all subscriptions
        tz_res = await client.put(
            "/api/v1/timezone",
            headers=auth_headers,
            json={"time_zone": "Asia/Kathmandu", "skipped": False},
        )
        assert tz_res.status_code == 200
        assert tz_res.json()["timezone"]["time_zone"] == "Asia/Kathmandu"
        assert tz_res.json()["timezone"]["utc_offset"] == "UTC+05:45"

        # 8. DELETE single subscription
        del_res = await client.delete(f"/api/v1/subscriptions/{sub_id}", headers=auth_headers)
        assert del_res.status_code == 200
        assert del_res.json()["subscriptions"] == []

        # 9. DELETE subscriber cleans up account
        unsub_res = await client.delete("/api/v1/subscriber", headers=auth_headers)
        assert unsub_res.status_code == 200
        assert unsub_res.json()["user"]["registered"] is False
