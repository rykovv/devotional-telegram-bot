"""Unit tests for Telegram Mini App initData HMAC-SHA256 verification and IP->TZ extraction."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest

from devotional_bot.webapp.auth import InitDataValidationError, verify_telegram_init_data
from devotional_bot.webapp.ip_timezone import IpTimezoneResolver, extract_client_ip, is_public_ip


def make_signed_init_data(
    *,
    bot_token: str,
    user: dict[str, object],
    auth_date: int | None = None,
) -> str:
    ts = auth_date if auth_date is not None else int(time.time())
    fields = {
        "auth_date": str(ts),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(user, separators=(",", ":")),
    }
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    signature = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    fields["hash"] = signature
    return urlencode(fields)


def test_verify_init_data_valid() -> None:
    token = "123456:ABC-DEF_TEST_TOKEN"
    raw = make_signed_init_data(
        bot_token=token,
        user={"id": 424242, "first_name": "María", "username": "maria_dev"},
    )
    user = verify_telegram_init_data(raw, bot_token=token)
    assert user.id == 424242
    assert user.first_name == "María"
    assert user.username == "maria_dev"


def test_verify_init_data_rejects_tampered_payload() -> None:
    token = "123456:ABC-DEF_TEST_TOKEN"
    raw = make_signed_init_data(bot_token=token, user={"id": 42, "first_name": "Ana"})
    tampered = raw.replace("Ana", "Admin")
    with pytest.raises(InitDataValidationError):
        verify_telegram_init_data(tampered, bot_token=token)


def test_verify_init_data_rejects_wrong_token() -> None:
    raw = make_signed_init_data(
        bot_token="123456:REAL_TOKEN",
        user={"id": 42, "first_name": "Ana"},
    )
    with pytest.raises(InitDataValidationError):
        verify_telegram_init_data(raw, bot_token="123456:OTHER_TOKEN")


def test_verify_init_data_rejects_expired_auth_date() -> None:
    token = "123456:ABC-DEF_TEST_TOKEN"
    now = 1_750_000_000
    raw = make_signed_init_data(
        bot_token=token,
        user={"id": 42, "first_name": "Ana"},
        auth_date=now - 90_000,
    )
    with pytest.raises(InitDataValidationError, match="expired"):
        verify_telegram_init_data(raw, bot_token=token, max_age_seconds=86400, now_epoch=now)


def test_extract_client_ip_and_public_check() -> None:
    assert (
        extract_client_ip(x_forwarded_for="8.8.8.8, 10.0.0.1", peer_host="127.0.0.1")
        == "8.8.8.8"
    )
    assert extract_client_ip(x_real_ip="1.1.1.1", peer_host="127.0.0.1") == "1.1.1.1"
    assert extract_client_ip(peer_host="127.0.0.1") == "127.0.0.1"
    assert is_public_ip("8.8.8.8") is True
    assert is_public_ip("127.0.0.1") is False
    assert is_public_ip("192.168.1.50") is False
    assert is_public_ip("10.0.0.5") is False


@pytest.mark.asyncio
async def test_ip_resolver_handles_private_ip_and_caches_public_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolver = IpTimezoneResolver(api_url_template="https://example.invalid/{ip}")

    # Private IP skips lookup cleanly
    priv = await resolver.resolve(peer_host="127.0.0.1")
    assert priv.time_zone is None
    assert priv.source == "private_ip"

    # Mock HTTP lookup for public IP and verify caching
    calls = 0

    async def fake_http_lookup(ip_str: str) -> str | None:
        nonlocal calls
        calls += 1
        return "Asia/Kolkata"

    monkeypatch.setattr(resolver, "_lookup_http_api", fake_http_lookup)

    first = await resolver.resolve(x_forwarded_for="8.8.8.8")
    assert first.time_zone == "Asia/Kolkata"
    assert first.utc_offset == "UTC+05:30"
    assert first.source == "ip_api"
    assert calls == 1

    second = await resolver.resolve(x_forwarded_for="8.8.8.8")
    assert second.time_zone == "Asia/Kolkata"
    assert second.source == "cache"
    assert calls == 1


def test_settings_accepts_empty_optional_env_strings() -> None:
    from devotional_bot.config import Settings

    s = Settings(
        bot_token="1234567890:TEST_TOKEN",
        admin_chat_id=12345,
        webapp_url="",
        webapp_dev_user_id="",  # type: ignore[arg-type]
        donation_url="   ",
        donation_bank_details="",
        geoip_db_path="",  # type: ignore[arg-type]
    )
    assert s.webapp_url is None
    assert s.webapp_dev_user_id is None
    assert s.donation_url is None
    assert s.donation_bank_details is None
    assert s.geoip_db_path is None
