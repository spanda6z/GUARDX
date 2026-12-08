# Auto-Protect position state and coordinator

GUARDX now stores token positions and Auto-Protect state in the `positions`
table. Apply Alembic revisions `0003_positions` and `0004_protect_decision`
before using the current SQL repository.

## Stored position data

- Token mint and raw token quantity (stored as a decimal integer string to
  preserve SPL token precision).
- USD cost basis and peak executable USD value (decimal database columns).
- Auto-Protect opt-in flag and whether initial capital has been recovered.
- Open/closed status and a pending action key used to prevent overlapping exits.
- The reserved Auto-Protect action and exact sell fraction, persisted with the lock
  so a worker cannot substitute a different exit decision.
- Position opening and update timestamps.

The SQL repository supports open-position lookup, opt-in changes, monotonic peak
updates, exclusive pending-exit reservation, verified recovery-state updates,
partial/full exit settlement, and refresh after a verified manual trade.

## Coordinator contract

`AutoProtectCoordinator.evaluate_and_reserve` accepts a quote-derived
`executable_value_usd` and a caller-provided unique `action_key`. It loads the
persisted position, updates the peak, evaluates the rule engine, and reserves
the position only when an exit decision is produced.

A returned `reserved=True` means only that the position was atomically locked
for the supplied action key. It does **not** mean a swap was signed, submitted,
or confirmed. The next worker must:

1. Re-read the position and verify the pending action key.
2. Refresh the token balance and obtain a new executable sell quote.
3. Recalculate the exact raw token amount from the decision fraction.
4. Pass the sell through the guarded trade executor with a deterministic
   idempotency key and explicit user/operator policy checks.
5. Reconcile the signature to finalized status before changing position state.
6. On a confirmed initial recovery, update remaining token quantity and mark
   initials recovered; on a confirmed full exit, close the position.
7. On an ambiguous submission, retain the pending lock and quarantine for
   reconciliation/manual review. Never clear the lock and blindly retry.

## Reserved exit worker

`AutoProtectExitWorker.execute_reserved` now consumes a successful reservation.
It verifies that the action key still owns the position lock, resolves the
user's active persisted Privy wallet, reads finalized SPL token balances, and
caps the sell amount at the lower of the chain balance and recorded position
quantity. It then calls the same guarded `TradeExecutor` used for manual swaps,
so the normal pause, mainnet, amount, slippage, quote-impact, and idempotency
checks still apply.

The worker only updates position quantity and recovery state after the trade
executor reports finalized confirmation and a second finalized token-balance
read succeeds. Each quantity change resets the stored executable peak so the
post-exit trailing stop starts from a value quoted for the remaining balance. The repository settlement is atomic and requires the matching
pending action key. A failed post-trade balance read or ambiguous trade leaves
the reservation in place for reconciliation/manual review; the worker never
blindly retries.

`SolanaRpcProvider.get_token_balance_raw` sums all finalized SPL token
accounts for the wallet and mint. The worker is an executable service, not yet
a scheduled monitor: a production scheduler, quote freshness policy, alerting,
and operational review are still required. Quotes and stored cost basis must
be in the same currency. Positions should be created from verified fills and
on-chain balances; the repository itself cannot establish that provenance.


## One-pass monitor

`AutoProtectMonitor.run_once` loads opted-in open positions, resolves each
active wallet, reads finalized SPL balances, and requests a Jupiter sell quote
for the recorded token quantity capped by the chain balance. It converts the
wrapped-SOL output to USD using an injected SOL/USD price provider, enforces a
configured quote-impact ceiling, and passes the executable valuation to the
coordinator. A reserved decision is immediately handed to the exit worker,
which fetches another fresh quote through `TradeExecutor` before submission.

The monitor is a one-pass service only. Production still needs a host scheduler,
a trustworthy low-latency SOL/USD price source, monitoring/alerts, and an
operational process for positions left locked after ambiguous outcomes.

## Safety boundaries

- Auto-Protect is opt-in and disabled on newly created positions.
- Only open positions with Auto-Protect enabled can reserve automated exits.
- A pending exit prevents another automated exit reservation for that position.
- Manual trade refreshes must be based on verified on-chain fills/balances.
- Do not enable mainnet trading until Privy authorization, fee/rent reserves,
  operator limits, production RPC, and end-to-end mainnet tests are reviewed.
