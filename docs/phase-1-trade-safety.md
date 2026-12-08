# Phase 1 — trade safety boundary

This commit adds provider contracts and a guarded orchestration boundary. It does **not**
connect to Privy, Jupiter, Telegram, or a Solana RPC endpoint, and it cannot send a real
transaction by itself.

## Execution sequence

1. Require mainnet enablement, unpaused trading, explicit user confirmation, valid mints,
   amount cap, slippage cap, and a unique action key.
2. Atomically reserve the action key in durable storage.
3. Request a fresh Jupiter quote and verify that its mints and input amount match the
   confirmed request; reject excessive price impact.
4. Submit through the wallet provider integration.
5. Persist the signature immediately, then query the chain for status.
6. Mark confirmed only after chain confirmation. A pending/uncertain submission retains
   its reservation and must be reconciled by signature before any retry.

## Required before mainnet

- Implement a durable SQL-backed repository with a unique constraint on action keys.
- Implement Privy wallet creation and signing using provider-managed authorization; never
  export private keys or log secrets.
- Implement Jupiter Swap API v2 quote and swap transaction handling.
- Implement Solana RPC transaction confirmation and reconciliation, including timeouts,
  dropped transactions, and provider disagreement.
- Add token-account/rent/priority-fee checks, SOL reserve checks, and withdrawal safeguards.
- Verify wallet ownership mapping and one-wallet-per-Telegram-user with database constraints.
- Run provider contract tests and tiny-value mainnet tests only after an explicit operator
  review. Keep the production pause switch enabled until those gates pass.

The in-memory test repository is test-only. It is not suitable for production.
