# GUARDX

Solana mainnet Telegram trading bot scaffold based on the supplied Builder Spec.

> You pick the coin. We watch the exit.

## Status

The Telegram dashboard, Solana token lookup, DexScreener market snapshot,
on-chain SPL/Token-2022 positions, Jupiter quote previews, encrypted-wallet
signer, and guarded trade orchestration are implemented.

**Mainnet trading remains hard-disabled in code.** Buy/sell confirmations are
routed through the trade policy gate, which rejects execution. Quote previews
do not create, sign, or broadcast transactions. Cost basis and P&L remain
Unknown until verified fills are persisted.

Wallet creation is currently disabled on the deployed service because
`WALLET_ENCRYPTION_KEY` is not configured. Do not deposit real funds until
secure import, recovery/key rotation, full fee/rent checks, transaction
reconciliation, and independent security review are complete.

## Stack
- Python and python-telegram-bot
- GUARDX-managed Solana wallets protected with AES-256-GCM
- Jupiter Swap API v2
- Solana RPC provider
- Persistent database

## Layout
- app/bot/: Telegram handlers and conversation flows
- app/services/: wallet vault, trade, quote, risk, and watcher services
- app/db/: persistence
- docs/: implementation and security notes
- tests/: automated tests

## Local setup
    python -m venv .venv
    source .venv/bin/activate
    pip install -e '.[dev]'
    cp .env.example .env
    pytest

Set WALLET_ENCRYPTION_KEY to a locally generated base64-encoded random
32-byte value in your secret manager. Never commit it or paste it into chat.
See docs/wallet-custody.md.

Never commit credentials or use real funds until Phase 1 is independently verified.
