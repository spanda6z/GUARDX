"""Add persisted token positions and Auto-Protect state."""

import sqlalchemy as sa
from alembic import op

revision = "0003_positions"
down_revision = "0002_wallet_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "positions",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("position_key", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("token_mint", sa.String(length=64), nullable=False),
        sa.Column("token_amount_raw", sa.String(length=100), nullable=False),
        sa.Column("cost_basis_usd", sa.Numeric(precision=38, scale=18), nullable=False),
        sa.Column("peak_value_usd", sa.Numeric(precision=38, scale=18), nullable=False, server_default="0"),
        sa.Column("initials_recovered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("auto_protect_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column("pending_action_key", sa.String(length=128), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("position_key", name="uq_positions_position_key"),
    )
    op.create_index("ix_positions_user_id", "positions", ["user_id"])
    op.create_index("ix_positions_token_mint", "positions", ["token_mint"])


def downgrade() -> None:
    op.drop_index("ix_positions_token_mint", table_name="positions")
    op.drop_index("ix_positions_user_id", table_name="positions")
    op.drop_table("positions")
