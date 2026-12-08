"""Add immutable Auto-Protect exit audit events."""

import sqlalchemy as sa
from alembic import op

revision = "0005_protect_exit_events"
down_revision = "0004_protect_decision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auto_protect_exit_events",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("action_key", sa.String(length=128), nullable=False),
        sa.Column("position_key", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("sell_fraction", sa.Numeric(precision=38, scale=18), nullable=False),
        sa.Column("signature", sa.String(length=128), nullable=False),
        sa.Column("sold_amount_raw", sa.String(length=100), nullable=False),
        sa.Column("remaining_amount_raw", sa.String(length=100), nullable=False),
        sa.Column("confirmed_slot", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("action_key", name="uq_auto_protect_exit_events_action_key"),
    )
    op.create_index(
        "ix_auto_protect_exit_events_position_key",
        "auto_protect_exit_events",
        ["position_key"],
    )
    op.create_index(
        "ix_auto_protect_exit_events_user_id",
        "auto_protect_exit_events",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_auto_protect_exit_events_user_id", table_name="auto_protect_exit_events")
    op.drop_index("ix_auto_protect_exit_events_position_key", table_name="auto_protect_exit_events")
    op.drop_table("auto_protect_exit_events")
