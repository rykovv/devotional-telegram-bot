"""Exhaustive unit tests for universal DST and global timezone scheduling."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from devotional_bot.domain.scheduling import (
    compute_content_date,
    compute_next_send_utc,
    format_hour_12h,
    format_hour_short,
    parse_legacy_12h_hour,
    resolve_local_wall_time,
    resolve_timezone,
)


def test_legacy_12h_swap_bug_fixed() -> None:
    """Verify historical 12am/12pm swap is permanently fixed."""
    assert parse_legacy_12h_hour("12am") == 0
    assert parse_legacy_12h_hour("1am") == 1
    assert parse_legacy_12h_hour("11am") == 11
    assert parse_legacy_12h_hour("12pm") == 12
    assert parse_legacy_12h_hour("1pm") == 13
    assert parse_legacy_12h_hour("10pm") == 22
    assert parse_legacy_12h_hour("11pm") == 23

    for hour in range(24):
        assert parse_legacy_12h_hour(format_hour_short(hour)) == hour

    assert format_hour_12h(0) == "12:00 am"
    assert format_hour_12h(12) == "12:00 pm"
    assert format_hour_12h(22) == "10:00 pm"


def test_northern_hemisphere_spring_forward_gap_los_angeles() -> None:
    """2026-03-08 in America/Los_Angeles: clocks jump 02:00 PST -> 03:00 PDT (10:00 UTC)."""
    tz = ZoneInfo("America/Los_Angeles")
    # 02:00 local does not exist on 2026-03-08; must fire at 03:00 PDT (10:00 UTC) instead of skipping!
    utc_dt = resolve_local_wall_time(date(2026, 3, 8), 2, 0, tz)
    assert utc_dt == datetime(2026, 3, 8, 10, 0, tzinfo=UTC)
    assert utc_dt.astimezone(tz).hour == 3

    # 07:00 local on the same day must use PDT (-07:00) -> 14:00 UTC (not 15:00 PST)
    utc_7am = resolve_local_wall_time(date(2026, 3, 8), 7, 0, tz)
    assert utc_7am == datetime(2026, 3, 8, 14, 0, tzinfo=UTC)


def test_europe_madrid_spring_forward_and_fall_back() -> None:
    """2026-03-29 (02:00->03:00 CEST) and 2026-10-25 (03:00->02:00 CET) in Europe/Madrid."""
    tz = ZoneInfo("Europe/Madrid")

    # Spring-forward gap: 02:00 does not exist -> resolves to 03:00 CEST (01:00 UTC)
    gap_utc = resolve_local_wall_time(date(2026, 3, 29), 2, 0, tz)
    assert gap_utc == datetime(2026, 3, 29, 1, 0, tzinfo=UTC)
    assert gap_utc.astimezone(tz).hour == 3

    # Fall-back fold: 02:00 happens twice (00:00 UTC CEST and 01:00 UTC CET)
    first_fold = resolve_local_wall_time(date(2026, 10, 25), 2, 0, tz)
    assert first_fold == datetime(2026, 10, 25, 0, 0, tzinfo=UTC)

    # After marking 2026-10-25 sent, next send MUST be 2026-10-26 02:00 CET (01:00 UTC) — zero duplicate!
    next_sched = compute_next_send_utc(
        tz=tz,
        preferred_hour=2,
        now_utc=datetime(2026, 10, 25, 0, 5, tzinfo=UTC),
        last_sent_local_date=date(2026, 10, 25),
    )
    assert next_sched.target_local_date == date(2026, 10, 26)
    assert next_sched.next_send_at_utc == datetime(2026, 10, 26, 1, 0, tzinfo=UTC)


def test_los_angeles_fall_back_no_duplicate_delivery() -> None:
    """2026-11-01 in America/Los_Angeles: 01:00 occurs twice (08:00 UTC PDT & 09:00 UTC PST)."""
    tz = ZoneInfo("America/Los_Angeles")
    first_1am = resolve_local_wall_time(date(2026, 11, 1), 1, 0, tz)
    assert first_1am == datetime(2026, 11, 1, 8, 0, tzinfo=UTC)

    # Once delivered at 08:00 UTC with last_sent_local_date=2026-11-01, next send is 2026-11-02 01:00 PST (09:00 UTC)
    next_sched = compute_next_send_utc(
        tz=tz,
        preferred_hour=1,
        now_utc=datetime(2026, 11, 1, 8, 1, tzinfo=UTC),
        last_sent_local_date=date(2026, 11, 1),
    )
    assert next_sched.target_local_date == date(2026, 11, 2)
    assert next_sched.next_send_at_utc == datetime(2026, 11, 2, 9, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("iana", "local_day", "local_hour", "expected_utc"),
    [
        # India UTC+05:30 (no DST)
        ("Asia/Kolkata", date(2026, 6, 15), 7, datetime(2026, 6, 15, 1, 30, tzinfo=UTC)),
        # Nepal UTC+05:45 (no DST)
        ("Asia/Kathmandu", date(2026, 6, 15), 7, datetime(2026, 6, 15, 1, 15, tzinfo=UTC)),
        # Newfoundland winter UTC-03:30 and summer UTC-02:30
        ("America/St_Johns", date(2026, 1, 15), 7, datetime(2026, 1, 15, 10, 30, tzinfo=UTC)),
        ("America/St_Johns", date(2026, 7, 15), 7, datetime(2026, 7, 15, 9, 30, tzinfo=UTC)),
        # Australia/Adelaide winter UTC+09:30 and summer UTC+10:30
        ("Australia/Adelaide", date(2026, 7, 15), 7, datetime(2026, 7, 14, 21, 30, tzinfo=UTC)),
        ("Australia/Adelaide", date(2026, 1, 15), 7, datetime(2026, 1, 14, 20, 30, tzinfo=UTC)),
        # Australia/Lord_Howe 30-minute DST shift (+10:30 winter / +11:00 summer)
        ("Australia/Lord_Howe", date(2026, 7, 15), 7, datetime(2026, 7, 14, 20, 30, tzinfo=UTC)),
        ("Australia/Lord_Howe", date(2026, 1, 15), 7, datetime(2026, 1, 14, 20, 0, tzinfo=UTC)),
        # Pacific/Chatham +12:45 winter / +13:45 summer
        ("Pacific/Chatham", date(2026, 7, 15), 7, datetime(2026, 7, 14, 18, 15, tzinfo=UTC)),
        ("Pacific/Chatham", date(2026, 1, 15), 7, datetime(2026, 1, 14, 17, 15, tzinfo=UTC)),
        # Southern Hemisphere Chile (America/Santiago): Jan is summer (-03:00), Jul is winter (-04:00)
        ("America/Santiago", date(2026, 1, 15), 7, datetime(2026, 1, 15, 10, 0, tzinfo=UTC)),
        ("America/Santiago", date(2026, 7, 15), 7, datetime(2026, 7, 15, 11, 0, tzinfo=UTC)),
    ],
)
def test_global_non_integer_and_hemisphere_offsets(
    iana: str, local_day: date, local_hour: int, expected_utc: datetime
) -> None:
    tz = ZoneInfo(iana)
    assert resolve_local_wall_time(local_day, local_hour, 0, tz) == expected_utc


def test_lord_howe_30_minute_spring_forward_gap() -> None:
    """Lord Howe Island jumps 02:00 (+10:30) -> 02:30 (+11:00) on first Sunday of October."""
    tz = ZoneInfo("Australia/Lord_Howe")
    # 2026-10-04: 02:00 jumps to 02:30 (+11:00) = 2026-10-03 15:30 UTC
    gap_utc = resolve_local_wall_time(date(2026, 10, 4), 2, 0, tz)
    assert gap_utc == datetime(2026, 10, 3, 15, 30, tzinfo=UTC)
    local_resolved = gap_utc.astimezone(tz)
    assert (local_resolved.hour, local_resolved.minute) == (2, 30)


def test_skipped_timezone_winter_and_summer_content_date() -> None:
    """Skipped-timezone users receive tomorrow's devotional at 10pm Pacific in BOTH PST and PDT."""
    tz = resolve_timezone(None, timezone_skipped=True)

    # Summer (PDT, UTC-7): July 14 22:00 PDT = July 15 05:00 UTC -> devotional for July 15
    summer_utc = resolve_local_wall_time(date(2026, 7, 14), 22, 0, tz)
    assert summer_utc == datetime(2026, 7, 15, 5, 0, tzinfo=UTC)
    assert compute_content_date(tz=tz, delivery_utc=summer_utc, content_day_offset=1) == date(2026, 7, 15)

    # Winter (PST, UTC-8): Jan 14 22:00 PST = Jan 15 06:00 UTC -> devotional for Jan 15 (was broken in v1!)
    winter_utc = resolve_local_wall_time(date(2026, 1, 14), 22, 0, tz)
    assert winter_utc == datetime(2026, 1, 15, 6, 0, tzinfo=UTC)
    assert compute_content_date(tz=tz, delivery_utc=winter_utc, content_day_offset=1) == date(2026, 1, 15)
