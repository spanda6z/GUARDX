"""Create durable trade action ledger."""

from alembic import op
import sqlalchemy as sa

revision = "0001_trade_actions"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trade_actions",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("action_key", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="reserved"),
        sa.Column("signature", sa.String(length=128), nullable=True),
        sa.Column("error", sa.String(length=1000), nullable=True),
        sa.Column("slot", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("action_key", name="uq_trade_actions_action_key"),
    )
    op.create_index("ix_trade_actions_user_id", "trade_actions", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_trade_actions_user_id", table_name="trade_actions")
    op.drop_table("trade_actions")
