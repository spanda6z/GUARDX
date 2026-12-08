from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TradeAction(Base):
    __tablename__ = "trade_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="reserved")
    signature: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    slot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now(), nullable=False
    )


class WalletAccount(Base):
    """One provider-managed wallet identity reserved per Telegram user."""

    __tablename__ = "wallet_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    provider_wallet_id: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True
    )
    address: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="provisioning")
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now(), nullable=False
    )



class Position(Base):
    """Persisted token position and Auto-Protect state.

    Monetary values are decimal USD estimates derived from verified fills and
    executable quotes. Raw token quantity is stored as text to avoid integer
    width and floating-point precision loss.
    """

    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    token_mint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    token_amount_raw: Mapped[str] = mapped_column(String(100), nullable=False)
    cost_basis_usd: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)
    peak_value_usd: Mapped[Decimal] = mapped_column(
        Numeric(38, 18), nullable=False, default=Decimal(0)
    )
    initials_recovered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    auto_protect_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    pending_action_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pending_action: Mapped[str | None] = mapped_column(String(32), nullable=True)
    pending_sell_fraction: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now(), nullable=False
    )


class AutoProtectExitEvent(Base):
    """Immutable audit record for a finalized automated exit."""

    __tablename__ = "auto_protect_exit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    position_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    sell_fraction: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)
    signature: Mapped[str] = mapped_column(String(128), nullable=False)
    sold_amount_raw: Mapped[str] = mapped_column(String(100), nullable=False)
    remaining_amount_raw: Mapped[str] = mapped_column(String(100), nullable=False)
    confirmed_slot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
