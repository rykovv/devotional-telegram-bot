"""v2 schema creation and legacy v1 DST/timezone data migration.

Supports both:
1. Fresh empty databases (creates all v2 tables & indexes directly).
2. Existing legacy v1 PostgreSQL databases (upgrades columns, fixes the historical
   12am/12pm swap bug by mapping '12am' -> 0 and '12pm' -> 12, migrates 'skipped'
   timezones to timezone_skipped=True + content_day_offset=1, computes initial
   next_send_at_utc via ZoneInfo, and drops utc_offset / preferred_time_utc).

Revision ID: 0001_v2_schema_dst
Revises: None
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

from devotional_bot.db.models import Base
from devotional_bot.domain.scheduling import (
    DEFAULT_SKIPPED_HOUR,
    compute_next_send_utc,
    parse_legacy_12h_hour,
    resolve_timezone,
)

revision: str = "0001_v2_schema_dst"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "subscribers" not in existing_tables:
        # Fresh database: create full v2 schema directly from SQLAlchemy metadata
        Base.metadata.create_all(bind=bind)
        return

    # Legacy v1 database upgrade path
    now_utc = datetime.now(timezone.utc)
    sub_cols = {c["name"] for c in inspector.get_columns("subscribers")}
    subs_cols = {c["name"] for c in inspector.get_columns("subscriptions")}
    stats_cols = {c["name"] for c in inspector.get_columns("statistics")} if "statistics" in existing_tables else set()
    quiz_cols = {c["name"] for c in inspector.get_columns("quizzes")} if "quizzes" in existing_tables else set()

    # 1. Subscribers table upgrades
    if "timezone_skipped" not in sub_cols:
        op.add_column(
            "subscribers",
            sa.Column("timezone_skipped", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if "is_active" not in sub_cols:
        op.add_column(
            "subscribers",
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    if "created_at" not in sub_cols:
        op.add_column(
            "subscribers",
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )

    # 2. Subscriptions table upgrades
    if "preferred_hour" not in subs_cols:
        op.add_column(
            "subscriptions",
            sa.Column("preferred_hour", sa.SmallInteger(), nullable=False, server_default="22"),
        )
    if "preferred_minute" not in subs_cols:
        op.add_column(
            "subscriptions",
            sa.Column("preferred_minute", sa.SmallInteger(), nullable=False, server_default="0"),
        )
    if "content_day_offset" not in subs_cols:
        op.add_column(
            "subscriptions",
            sa.Column("content_day_offset", sa.SmallInteger(), nullable=False, server_default="0"),
        )
    if "next_send_at_utc" not in subs_cols:
        op.add_column(
            "subscriptions",
            sa.Column("next_send_at_utc", sa.DateTime(timezone=True), nullable=True),
        )
    if "last_sent_local_date" not in subs_cols:
        op.add_column(
            "subscriptions",
            sa.Column("last_sent_local_date", sa.Date(), nullable=True),
        )
    if "delivered_days" not in subs_cols:
        op.add_column(
            "subscriptions",
            sa.Column("delivered_days", sa.Integer(), nullable=False, server_default="0"),
        )
    if "is_active" not in subs_cols:
        op.add_column(
            "subscriptions",
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    if "created_at" not in subs_cols:
        op.add_column(
            "subscriptions",
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )

    # 3. Backfill subscribers
    rows = bind.execute(sa.text("SELECT id, time_zone, creation_utc FROM subscribers")).mappings().all()
    tz_by_subscriber: dict[int, tuple[str | None, bool]] = {}
    for row in rows:
        sub_id = int(row["id"])
        raw_tz = row["time_zone"]
        skipped = raw_tz == "skipped" or raw_tz is None
        clean_tz = None if skipped else str(raw_tz)
        epoch = row["creation_utc"]
        created_dt = (
            datetime.fromtimestamp(float(epoch), tz=timezone.utc)
            if epoch is not None
            else now_utc
        )
        tz_by_subscriber[sub_id] = (clean_tz, skipped)
        bind.execute(
            sa.text(
                "UPDATE subscribers "
                "SET time_zone = :tz, timezone_skipped = :skipped, created_at = :created_at "
                "WHERE id = :id"
            ),
            {"tz": clean_tz, "skipped": skipped, "created_at": created_dt, "id": sub_id},
        )

    # 4. Backfill subscriptions (fixes legacy 12am/12pm swap & computes next_send_at_utc via ZoneInfo)
    if "preferred_time_local" in subs_cols:
        sub_rows = bind.execute(
            sa.text(
                "SELECT id, subscriber_id, preferred_time_local, creation_utc FROM subscriptions"
            )
        ).mappings().all()
        for row in sub_rows:
            sub_id = int(row["subscriber_id"])
            tz_name, skipped = tz_by_subscriber.get(sub_id, (None, True))
            tz = resolve_timezone(tz_name, skipped)

            if skipped:
                hour = DEFAULT_SKIPPED_HOUR
                content_offset = 1
            else:
                raw_label = row["preferred_time_local"] or "10pm"
                try:
                    hour = parse_legacy_12h_hour(str(raw_label))
                except ValueError:
                    hour = DEFAULT_SKIPPED_HOUR
                content_offset = 0

            epoch = row["creation_utc"]
            created_dt = (
                datetime.fromtimestamp(float(epoch), tz=timezone.utc)
                if epoch is not None
                else now_utc
            )
            delivered_days = max(0, (now_utc - created_dt).days)
            sched = compute_next_send_utc(
                tz=tz,
                preferred_hour=hour,
                preferred_minute=0,
                now_utc=now_utc,
            )

            bind.execute(
                sa.text(
                    "UPDATE subscriptions "
                    "SET preferred_hour = :hour, preferred_minute = 0, "
                    "    content_day_offset = :offset, next_send_at_utc = :next_send, "
                    "    delivered_days = :days, created_at = :created_at "
                    "WHERE id = :id"
                ),
                {
                    "hour": hour,
                    "offset": content_offset,
                    "next_send": sched.next_send_at_utc,
                    "days": delivered_days,
                    "created_at": created_dt,
                    "id": row["id"],
                },
            )

    # 5. Tighten NOT NULL constraints and drop obsolete DST/offset columns
    op.alter_column("subscribers", "created_at", nullable=False)
    op.alter_column("subscriptions", "next_send_at_utc", nullable=False)
    op.alter_column("subscriptions", "created_at", nullable=False)

    for obsolete in ("utc_offset", "preferred_time_utc", "preferred_time_local", "creation_utc"):
        if obsolete in subs_cols:
            op.drop_column("subscriptions", obsolete)
    if "creation_utc" in sub_cols:
        op.drop_column("subscribers", "creation_utc")

    # 6. Statistics & Quizzes timestamp upgrades
    if "statistics" in existing_tables:
        if "last_registered_at" not in stats_cols:
            op.add_column("statistics", sa.Column("last_registered_at", sa.DateTime(timezone=True)))
        if "last_subscribed_at" not in stats_cols:
            op.add_column("statistics", sa.Column("last_subscribed_at", sa.DateTime(timezone=True)))
        if "tzdata_version" not in stats_cols:
            op.add_column("statistics", sa.Column("tzdata_version", sa.String(32)))

    if "quizzes" in existing_tables and "completed_at" not in quiz_cols:
        op.add_column(
            "quizzes",
            sa.Column(
                "completed_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )

    # 7. Performance indexes
    op.create_index("ix_subscriptions_due", "subscriptions", ["is_active", "next_send_at_utc"], if_not_exists=True)
    op.create_index("ix_subscriptions_subscriber_id", "subscriptions", ["subscriber_id"], if_not_exists=True)
    op.create_index("ix_devotionals_name_month_day", "devotionals", ["name", "month", "day"], if_not_exists=True)
    op.create_index("ix_books_name_chapter", "books", ["name", "chapter_number"], if_not_exists=True)
    op.create_index("ix_bible_lookup", "bible", ["book_abbr", "chapter_number", "verse_chapter_number"], if_not_exists=True)
    op.create_index("ix_bible_verse_number", "bible", ["verse_bible_number"], unique=True, if_not_exists=True)
    op.create_index("ix_promises_random_order", "promises", ["random_order"], if_not_exists=True)
    op.create_index("ix_counsels_random_order", "counsels", ["random_order"], if_not_exists=True)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
