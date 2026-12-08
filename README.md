# GUARDX

Solana mainnet Telegram trading bot scaffold based on the supplied Builder Spec.

> You pick the coin. We watch the exit.

## Status

Initial non-production scaffold. Live trading is disabled. Phase 1 must be verified on mainnet with tiny amounts before later phases.

## Stack
- Python and python-telegram-bot
- Privy operator-controlled wallets
- Jupiter Swap API v2
- Solana RPC provider
- Persistent database

## Layout
- `app/bot/`: Telegram handlers and conversation flows
- `app/services/`: wallet, trade, quote, risk, and watcher services
- `app/db/`: persistence
- `docs/`: implementation and security notes
- `tests/`: automated tests

## Local setup
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
pytest
```

Never commit credentials or use real funds until Phase 1 is independently verified.