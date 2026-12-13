"""Official Telegram Mini App `initData` HMAC-SHA256 verification.

Spec: https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl


class InitDataValidationError(ValueError):
    """Raised when Telegram WebApp initData fails signature or freshness validation."""


@dataclass(frozen=True, slots=True)
class TelegramWebAppUser:
    id: int
    first_name: str
    last_name: str | None = None
    username: str | None = None
    language_code: str | None = None


def verify_telegram_init_data(
    init_data: str,
    *,
    bot_token: str,
    max_age_seconds: int = 86400,
    now_epoch: int | None = None,
) -> TelegramWebAppUser:
    """Validate Telegram Mini App `initData` and return the authenticated user.

    Raises `InitDataValidationError` on missing fields, invalid HMAC signature,
    or expired `auth_date`.
    """
    if not init_data or not init_data.strip():
        raise InitDataValidationError("Missing Telegram initData.")

    pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=False)
    data = dict(pairs)

    received_hash = data.pop("hash", None)
    if not received_hash:
        raise InitDataValidationError("Missing hash in Telegram initData.")

    # Verify freshness of auth_date to mitigate replay attacks
    raw_auth_date = data.get("auth_date")
    if not raw_auth_date or not raw_auth_date.isdigit():
        raise InitDataValidationError("Missing or invalid auth_date in Telegram initData.")

    auth_date = int(raw_auth_date)
    current = now_epoch if now_epoch is not None else int(time.time())
    if current - auth_date > max_age_seconds:
        raise InitDataValidationError("Telegram initData has expired.")
    if auth_date - current > 300:
        raise InitDataValidationError("Telegram initData auth_date is in the future.")

    # Official Telegram HMAC-SHA256 check
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        raise InitDataValidationError("Invalid Telegram initData signature.")

    raw_user = data.get("user")
    if not raw_user:
        raise InitDataValidationError("Missing user payload in Telegram initData.")

    try:
        user_obj = json.loads(raw_user)
        user_id = int(user_obj["id"])
        first_name = str(user_obj.get("first_name") or "Usuario")
    except (ValueError, KeyError, TypeError) as exc:
        raise InitDataValidationError("Malformed user JSON in Telegram initData.") from exc

    return TelegramWebAppUser(
        id=user_id,
        first_name=first_name,
        last_name=user_obj.get("last_name"),
        username=user_obj.get("username"),
        language_code=user_obj.get("language_code"),
    )
