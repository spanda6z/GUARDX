"""Persist the decision bound to each Auto-Protect exit reservation."""

import sqlalchemy as sa
from alembic import op

revision = "0004_protect_decision"
down_revision = "0003_positions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("positions", sa.Column("pending_action", sa.String(length=32), nullable=True))
    op.add_column(
        "positions",
        sa.Column("pending_sell_fraction", sa.Numeric(precision=38, scale=18), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("positions", "pending_sell_fraction")
    op.drop_column("positions", "pending_action")
