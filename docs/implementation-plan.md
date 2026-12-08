# GUARDX implementation plan

## Phase 1 — wallet and swap path

- [x] Privy wallet provider and one-wallet-per-Telegram-user persistence.
- [x] Read-only SOL balance and transaction-status RPC adapter.
- [x] Jupiter Swap API v2 order/sign/execute adapter.
- [x] Persisted-wallet Privy signer factory and signer/address identity check.
- [x] Guarded trade runtime composed from SQL repositories, Privy, Jupiter and Solana RPC.
- [x] Durable idempotency reservation and conservative transaction reconciliation.
- [x] Mocked SQLite integration test for order → sign → execute → finalized settlement.
- [ ] Verify Privy authorization configuration against the deployed wallet policy.
- [ ] Complete rent, fee, priority-fee and withdrawal checks.
- [ ] Run tiny-value mainnet acceptance tests after security review.

**Status:** The code path is integrated and mocked end-to-end. Live Privy credentials, wallet authorization, and mainnet execution have not been configured or tested. Trading remains disabled by default.

## Phase 2 — persistence and positions

- [x] Persist wallet identities and trade-action lifecycle.
- [x] Add a durable position model/repository for raw token quantities, USD cost basis, peak executable value, recovery state, opt-in state and pending exits.
- [x] Add migrations and SQLite repository tests for persistence, exclusive exit reservation, decision-bound locks and manual-trade updates.
- [ ] Populate positions exclusively from verified fills and on-chain token balances; current repository accepts trusted inputs and does not yet prove their provenance.
- [ ] Reconcile position quantities and cost basis against on-chain transaction history.
- [ ] Verify restart recovery and manual trade adjustments.

## Phase 3 — Auto-Protect and limit orders

- [x] Add a deterministic, side-effect-free Auto-Protect rule evaluator:
  - Recover original capital at 2x by calculating the fraction of the remaining position to sell.
  - Apply a 30% trailing stop after initial capital has been recovered.
  - Apply a -35% stop before initial capital has been recovered.
  - Exit after 30 minutes when return is below 10%.
  - Exit the full position when a developer-sell trigger is supplied.
- [x] Add unit tests for each threshold, priority, disabled state and timestamp validation.
- [x] Persist opt-in settings, recovery state, peak executable value and pending-exit reservation state.
- [x] Persist immutable Auto-Protect exit history (action key, reserved decision, finalized signature, raw sold/remaining amounts and confirmed slot) atomically with position settlement.
- [x] Add a coordinator that evaluates quote-derived executable USD values and atomically reserves an exit on an opted-in open position.
- [x] Prevent overlapping automated exits with a persisted pending-action lock.
- [x] Persist the selected exit action and sell fraction inside the durable reservation; workers cannot substitute a different decision.
- [x] Add an exit worker that checks the decision-bound reservation, active wallet, finalized token balance, and delegates sell execution to the guarded trade executor.
- [x] Add finalized SPL token-balance aggregation and atomic settlement keyed to the reserved action.
- [x] Prevent verified manual-trade balance updates from clearing an in-flight Auto-Protect reservation; reconcile the reserved action first.
- [x] Keep the pending lock when trade outcome or post-trade balance is ambiguous; do not blindly retry.
- [x] Add a one-pass monitor that values positions with Jupiter sell quotes and an injected SOL/USD price provider, enforcing a quote-impact ceiling.
- [ ] Add host scheduling, result notifications and operational alerting.

- [ ] Cancel or update rules after manual sells and prevent duplicate exit orders.

The evaluator, coordinator and guarded exit worker are implemented as services, but no background monitor is scheduled. The worker requires fresh executable quote valuation from the coordinator and relies on the guarded trade executor for a second quote before submission.

## Phase 4 — risk, settings and fees

- [x] Enforce global pause, mainnet enablement, explicit confirmation, amount, slippage and price-impact gates in the trade executor.
- [ ] Enforce per-user daily-loss and max-open-position limits.
- [ ] Enforce priority-fee caps and complete SOL rent/fee reserve calculations.
- [ ] Confirm operator buy cap and trading-fee policy.
- [ ] Complete independent security review and legal review before public launch.

## Phase 5 — referrals, profit cards and group buy

- [ ] One-level referrals funded only from fees actually collected; prevent self-referrals.
- [ ] Generate profit cards only from verified fills; never expose wallet addresses.
- [ ] Group-buy action opens a private token card; no group trading.

## Phase 6 — separately reviewed advanced features

- [ ] Copy trading, disabled by default.
- [ ] Sniping, only after separate safety and abuse review.
- [ ] Signals are informational and never auto-buy.

## Open decisions

Trading fee, token-data provider, developer-sell detection provider and threshold, operator buy cap, RPC production provider, and Privy authorization policy remain deployment/product decisions. No live trading is enabled.

## Release rule

A green CI run proves only the automated tests pass. It does not prove Privy authorization, Jupiter production behavior, RPC reliability, or mainnet safety. Do not enable live trading until the unchecked release gates above are reviewed and explicitly approved.
