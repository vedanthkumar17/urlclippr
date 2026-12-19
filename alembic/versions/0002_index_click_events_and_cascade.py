"""Index click_events.link_id and cascade deletes from links.

Revision ID: 0002_index_click_cascade
Revises: 0001_initial_tables
Create Date: 2026-12-19 00:00:01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_index_click_cascade"
down_revision: str | None = "0001_initial_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        op.f("ix_click_events_link_id"),
        "click_events",
        ["link_id"],
        unique=False,
    )
    op.drop_constraint(
        "click_events_link_id_fkey",
        "click_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "click_events_link_id_fkey",
        "click_events",
        "links",
        ["link_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "click_events_link_id_fkey",
        "click_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "click_events_link_id_fkey",
        "click_events",
        "links",
        ["link_id"],
        ["id"],
    )
    op.drop_index(op.f("ix_click_events_link_id"), table_name="click_events")
