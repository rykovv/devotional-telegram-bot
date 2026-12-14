"""Widen questions.correct_option from VARCHAR(4) to VARCHAR(16).

Supports multi-character answers such as 'Falso' in es_CS_quiz.json.

Revision ID: 0002_widen_correct_opt
Revises: 0001_v2_schema_dst
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_widen_correct_opt"
down_revision: str | None = "0001_v2_schema_dst"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "questions",
        "correct_option",
        existing_type=sa.String(length=4),
        type_=sa.String(length=16),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "questions",
        "correct_option",
        existing_type=sa.String(length=16),
        type_=sa.String(length=4),
        existing_nullable=False,
    )
