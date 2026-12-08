# Phase 1 — trade safety boundary

The repository now contains provider contracts, guarded trade orchestration, SQL-backed
trade and wallet repositories, PostgreSQL migration scaffolding, and conservative transaction
reconciliation. A read-only Jupiter Swap API v2 quote client is implemented. Privy wallet
creation/signing, Jupiter transaction execution, and Solana RPC integration remain unimplemented.

## Execution sequence

1. Require mainnet enablement, unpaused trading, explicit user confirmation, valid mints,
   amount cap, slippage cap, and a unique action key.
2. Atomically reserve the action key in durable storage.
3. Request a fresh quote and verify its mints and input amount match the confirmed request;
   reject excessive price impact.
4. Submit through the wallet provider integration.
5. Persist the signature immediately, then query the chain for status.
6. Mark confirmed only after chain confirmation. A pending/uncertain submission retains
   its reservation and must be reconciled by signature before any retry.

## Reconciliation behavior

- A submitted action with a signature is checked against the chain; confirmed and failed
  outcomes are persisted.
- RPC errors and unconfirmed statuses remain pending; they are not treated as failures.
- A reserved action with no persisted signature is moved to `manual_review`. A crash may
  have occurred after an external submission but before the signature was saved. The bot
  must not blindly resubmit this action.
- The reconciler never submits or retries transactions. A separate operator-reviewed
  recovery procedure is required for ambiguous actions.

## Required before mainnet

- Implement and validate Privy wallet creation/signing with provider-managed authorization;
  never export private keys or log secrets.
- Complete Jupiter Swap API v2 transaction handling: signing/managed execution is not yet implemented.
- Implement and test Solana RPC transaction confirmation/reconciliation across timeouts,
  dropped transactions, and provider disagreement.
- Add token-account/rent/priority-fee checks, SOL reserve checks, and withdrawal safeguards.
- Verify wallet ownership mapping and one-wallet-per-Telegram-user with database constraints; a unique wallet reservation model is now present.
- Add reviewed PostgreSQL migrations, provider contract tests, and tiny-value mainnet tests
  after explicit operator review.
- Keep the production pause switch enabled until all release gates pass.
