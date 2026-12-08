# Implementation plan — Solana Telegram Trading Bot Builder Spec

## Phase 1 — prove wallet and swap path
- Validate Privy wallet creation and one-wallet-per-Telegram-account mapping.
- Implement SOL balance, deposit address, buy, partial/full sell, SOL withdrawal, and confirmations.
- Add fresh quote on confirmation, fee/rent checks, slippage guard, and transaction reconciliation.
- Acceptance: mainnet flows match Solscan using tiny amounts; duplicate taps cannot send twice.

## Phase 2 — persistence and positions
- Persist users, wallets, verified fills, positions, and history.
- Derive positions from on-chain balances and cost basis from verified fills.
- Acceptance: figures reconcile to on-chain history; restart preserves state.

## Phase 3 — Auto-Protect and limit orders
- Opt-in rules: recover initials at 2x, 30% trailing stop after initials, -35% stop before initials, 30-minute time exit if under +10%, developer sell trigger.
- Trigger from executable sell quotes, lock position while pending, reconcile before retry, notify every result.
- Prevent duplicate sells and update/cancel rules after manual trades.

## Phase 4 — risk, settings, fees
- Enforce operator buy cap, user daily-loss limit, max open positions, slippage cap, priority-fee cap, pause switch.
- Security review and legal advice required before public launch.

## Phase 5 — referrals, profit cards, group buy
- Referrals paid only from collected fees; one level; no self-referrals.
- Profit cards use verified fills and never show wallet addresses.
- Group buy button opens a private token card; no trading in groups.

## Phase 6 — separately reviewed advanced features
- Copytrade, sniping, and signals. Copytrade off by default; signals never auto-buy.

## Unresolved by the source spec
Trading fee; token-data provider; RPC provider; developer-sell threshold; operator buy cap. Privy, Jupiter, and Solana mainnet integrations remain unproven.
## GUARDX engineering progress
- [x] Define provider contracts for wallet, swap quote/submission, and chain status.
- [x] Add a guarded execution boundary with pause/mainnet gates, explicit confirmation,
      amount/slippage/price-impact limits, action-key reservation, and confirmation checks.
- [x] Add offline tests for disabled trading, successful confirmation, and duplicate actions.
- [x] Add SQLAlchemy trade-action persistence with a unique action-key constraint and
      durable reserved/submitted/confirmed/failed states.
- [x] Add SQLite-backed repository tests; production must use PostgreSQL and reviewed migrations.
- [x] Add a conservative reconciler for submitted/pending actions; ambiguous submissions are quarantined for manual review.
- [x] Add a unique wallet reservation per Telegram user with a durable wallet-account repository.
- [x] Add a read-only Jupiter Swap API v2 quote client with mocked HTTP tests.
- [x] Add Alembic migration infrastructure and an initial PostgreSQL trade-action ledger migration.
- [ ] Implement Privy wallet creation and signing; Jupiter transaction signing/execution; and Solana RPC adapter.
- [ ] Complete balance/rent/priority-fee/withdrawal checks and tiny-value mainnet verification.

See [Phase 1 trade safety](phase-1-trade-safety.md) for the required execution boundary and
mainnet release gates. The source spec's unresolved configuration choices remain unresolved;
no provider or threshold has been silently selected.
