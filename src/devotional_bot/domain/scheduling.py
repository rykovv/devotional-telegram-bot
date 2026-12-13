"""Universal Daylight Saving Time (DST) & global timezone scheduling engine.

Eliminates stored UTC offsets and periodic offset-mutation jobs (tzkeeper).
Works accurately across all IANA timezones, including:
- Half-hour and 45-minute UTC offsets (Asia/Kolkata, Asia/Kathmandu, America/St_Johns,
  Australia/Adelaide, Pacific/Chatham)
- 30-minute DST transitions (Australia/Lord_Howe)
- Northern and Southern Hemisphere DST transitions
- Spring-forward non-existent (gap) local hours
- Fall-back repeated (fold) local hours with strict idempotency via last_sent_local_date
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

DEFAULT_SKIPPED_TIMEZONE = "America/Los_Angeles"
DEFAULT_SKIPPED_HOUR = 22
DEFAULT_SKIPPED_MINUTE = 0

_LEGACY_12H_RE = re.compile(r"^\s*(\d{1,2})\s*(am|pm)\s*$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ScheduleResult:
    next_send_at_utc: datetime
    target_local_date: date


def resolve_timezone(
    time_zone: str | None,
    timezone_skipped: bool,
    *,
    default_skipped_tz: str = DEFAULT_SKIPPED_TIMEZONE,
) -> ZoneInfo:
    """Resolve the effective ZoneInfo for a subscriber."""
    if timezone_skipped or not time_zone or time_zone == "skipped":
        return ZoneInfo(default_skipped_tz)
    return ZoneInfo(time_zone)


def resolve_local_wall_time(
    local_date: date,
    hour: int,
    minute: int,
    tz: ZoneInfo,
) -> datetime:
    """Convert a desired local wall-clock time on local_date to an exact UTC instant.

    DST edge cases:
    - Fall-back (ambiguous / repeated local hour, e.g. 01:00 occurs twice):
      Uses `fold=0` (first occurrence). Combined with `last_sent_local_date`
      tracking, the second occurrence is never re-delivered.
    - Spring-forward (non-existent / gap local hour, e.g. 02:00 jumps to 03:00):
      Detects the gap via UTC round-trip and resolves to the first valid local
      instant immediately after the transition (e.g. 03:00 PDT), so users never
      miss a delivery on spring-forward day.
    """
    if not (0 <= hour <= 23):
        raise ValueError(f"preferred_hour must be in 0..23, got {hour}")
    if not (0 <= minute <= 59):
        raise ValueError(f"preferred_minute must be in 0..59, got {minute}")

    naive = datetime.combine(local_date, time(hour, minute))
    aware = naive.replace(tzinfo=tz, fold=0)

    # Round-trip through UTC to detect a spring-forward gap.
    utc_dt = aware.astimezone(UTC)
    roundtrip_local = utc_dt.astimezone(tz)
    if roundtrip_local.replace(tzinfo=None) != naive:
        # `naive` fell inside a spring-forward gap.
        # Compute the exact transition instant by finding where the offset shifts.
        return _first_valid_instant_after_gap(local_date, hour, minute, tz)

    return utc_dt


def _first_valid_instant_after_gap(
    local_date: date,
    hour: int,
    minute: int,
    tz: ZoneInfo,
) -> datetime:
    """Return the exact UTC instant when local wall time first reaches or passes (hour, minute)
    on a spring-forward day (e.g. 02:00 gap -> 03:00 local in US/EU, 02:00 -> 02:30 in Lord Howe).
    """
    naive_target = datetime.combine(local_date, time(hour, minute))
    # Start from the pre-transition interpretation (fold=0) and step back slightly,
    # then binary-search / scan at 1-minute resolution for the exact transition instant.
    # A DST gap is always <= 2 hours.
    probe_utc = (naive_target - timedelta(hours=2)).replace(tzinfo=tz, fold=0).astimezone(
        UTC
    )
    end_utc = probe_utc + timedelta(hours=5)

    # Binary search for the first UTC minute whose local wall-clock time >= naive_target
    low_min = 0
    high_min = int((end_utc - probe_utc).total_seconds() // 60)
    while low_min < high_min:
        mid = (low_min + high_min) // 2
        candidate_utc = probe_utc + timedelta(minutes=mid)
        candidate_local_naive = candidate_utc.astimezone(tz).replace(tzinfo=None)
        if candidate_local_naive >= naive_target:
            high_min = mid
        else:
            low_min = mid + 1

    return probe_utc + timedelta(minutes=low_min)


def compute_next_send_utc(
    *,
    tz: ZoneInfo,
    preferred_hour: int,
    preferred_minute: int = 0,
    now_utc: datetime,
    last_sent_local_date: date | None = None,
) -> ScheduleResult:
    """Compute the next UTC delivery instant strictly after `now_utc` (or >= if not yet sent today).

    When scheduling a brand-new subscription or rescheduling after a delivery:
    - Never schedules on or before `last_sent_local_date`.
    - Always returns a UTC instant strictly greater than `now_utc` so newly
      created subscriptions wait for the next occurrence instead of firing immediately
      for an hour that already passed.
    """
    now_utc = now_utc.replace(tzinfo=UTC) if now_utc.tzinfo is None else now_utc.astimezone(UTC)

    now_local_date = now_utc.astimezone(tz).date()
    if last_sent_local_date is not None:
        candidate_date = max(now_local_date, last_sent_local_date + timedelta(days=1))
    else:
        candidate_date = now_local_date

    candidate_utc = resolve_local_wall_time(candidate_date, preferred_hour, preferred_minute, tz)
    while candidate_utc <= now_utc:
        candidate_date += timedelta(days=1)
        candidate_utc = resolve_local_wall_time(
            candidate_date, preferred_hour, preferred_minute, tz
        )

    return ScheduleResult(next_send_at_utc=candidate_utc, target_local_date=candidate_date)


def compute_content_date(
    *,
    tz: ZoneInfo,
    delivery_utc: datetime,
    content_day_offset: int = 0,
) -> date:
    """Compute the calendar date (month/day) of the devotional to send for a delivery instant.

    For regular users (`content_day_offset == 0`), this is their local calendar date.
    For skipped-timezone users (`content_day_offset == 1`), 10pm Pacific on day D
    delivers day D+1's devotional in BOTH PST (-08:00) and PDT (-07:00).
    """
    if delivery_utc.tzinfo is None:
        delivery_utc = delivery_utc.replace(tzinfo=UTC)
    local_date = delivery_utc.astimezone(tz).date()
    return local_date + timedelta(days=content_day_offset)


def parse_legacy_12h_hour(label: str) -> int:
    """Parse legacy 12-hour string ('12am', '1am', ..., '12pm', ..., '11pm') to 24-hour int 0..23.

    Fixes the historical v1 bug where '12am' and '12pm' were swapped:
    - '12am' -> 0 (midnight)
    - '12pm' -> 12 (noon)
    """
    match = _LEGACY_12H_RE.match(label)
    if not match:
        raise ValueError(f"Invalid 12-hour time label: {label!r}")
    hour = int(match.group(1))
    period = match.group(2).lower()
    if not (1 <= hour <= 12):
        raise ValueError(f"Hour out of range in 12-hour label: {label!r}")
    if period == "am":
        return 0 if hour == 12 else hour
    return 12 if hour == 12 else hour + 12


def format_hour_12h(hour: int, minute: int = 0) -> str:
    """Format a 24-hour (0..23) hour cleanly for Spanish users (e.g. '12:00 am', '7:00 am', '12:00 pm', '10:00 pm')."""
    if not (0 <= hour <= 23):
        raise ValueError(f"Hour must be in 0..23, got {hour}")
    period = "am" if hour < 12 else "pm"
    h12 = hour % 12
    if h12 == 0:
        h12 = 12
    if minute == 0:
        return f"{h12}:00 {period}"
    return f"{h12}:{minute:02d} {period}"


def format_hour_short(hour: int) -> str:
    """Compact label for inline keyboard buttons (e.g. '12am', '7am', '12pm', '10pm')."""
    period = "am" if hour < 12 else "pm"
    h12 = hour % 12 or 12
    return f"{h12}{period}"
