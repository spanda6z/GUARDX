"""Store encrypted GUARDX-managed wallet secrets."""

import sqlalchemy as sa
from alembic import op

revision = "0006_encrypted_wallet_secrets"
down_revision = "0005_protect_exit_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("wallet_accounts", sa.Column("encrypted_private_key", sa.LargeBinary(), nullable=True))
    op.add_column("wallet_accounts", sa.Column("encryption_nonce", sa.LargeBinary(), nullable=True))
    op.add_column("wallet_accounts", sa.Column("key_version", sa.Integer(), nullable=True))
    op.add_column("wallet_accounts", sa.Column("wallet_source", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("wallet_accounts", "wallet_source")
    op.drop_column("wallet_accounts", "key_version")
    op.drop_column("wallet_accounts", "encryption_nonce")
    op.drop_column("wallet_accounts", "encrypted_private_key")
