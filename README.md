# GUARDX

Solana mainnet Telegram trading bot scaffold based on the supplied Builder Spec.

> You pick the coin. We watch the exit.

## Status

Non-production scaffold. Live trading is disabled. Wallet custody primitives
are under implementation; wallet creation/import must not be used with real
funds until migrations, secure import UI, recovery controls, and independent
security review are complete.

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
