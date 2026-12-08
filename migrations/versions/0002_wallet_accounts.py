"""Add one-wallet-per-user reservation table."""

from alembic import op
import sqlalchemy as sa

revision = "0002_wallet_accounts"
down_revision = "0001_trade_actions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wallet_accounts",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("provider_wallet_id", sa.String(length=128), nullable=True),
        sa.Column("address", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="provisioning"),
        sa.Column("error", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_wallet_accounts_user_id"),
        sa.UniqueConstraint("provider_wallet_id", name="uq_wallet_accounts_provider_wallet_id"),
        sa.UniqueConstraint("address", name="uq_wallet_accounts_address"),
    )


def downgrade() -> None:
    op.drop_table("wallet_accounts")
