"""Add nullable analytics columns and visitor_hash index to click_events.

Revision ID: 0003_click_analytics_cols
Revises: 0002_index_click_cascade
Create Date: 2026-12-19 11:15:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_click_analytics_cols"
down_revision: str | None = "0002_index_click_cascade"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("click_events", sa.Column("country", sa.String(length=2), nullable=True))
    op.add_column("click_events", sa.Column("region", sa.String(length=64), nullable=True))
    op.add_column("click_events", sa.Column("city", sa.String(length=64), nullable=True))
    op.add_column("click_events", sa.Column("device", sa.String(length=16), nullable=True))
    op.add_column("click_events", sa.Column("browser", sa.String(length=32), nullable=True))
    op.add_column("click_events", sa.Column("os", sa.String(length=32), nullable=True))
    op.add_column("click_events", sa.Column("referrer", sa.String(length=512), nullable=True))
    op.add_column(
        "click_events",
        sa.Column("visitor_hash", sa.String(length=64), nullable=True),
    )
    op.create_index(
        op.f("ix_click_events_visitor_hash"),
        "click_events",
        ["visitor_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_click_events_visitor_hash"), table_name="click_events")
    op.drop_column("click_events", "visitor_hash")
    op.drop_column("click_events", "referrer")
    op.drop_column("click_events", "os")
    op.drop_column("click_events", "browser")
    op.drop_column("click_events", "device")
    op.drop_column("click_events", "city")
    op.drop_column("click_events", "region")
    op.drop_column("click_events", "country")
