# Solana RPC adapter

GUARDX now has a read-only JSON-RPC adapter for:

- SOL balance reads through `getBalance` at confirmed commitment.
- Signature lookups through `getSignatureStatuses` with transaction-history search.
- Finalized-only settlement: a merely confirmed transaction remains unresolved.
- Explicit RPC error handling; an unavailable RPC is never represented as a zero balance.

The adapter does not sign, send, or retry transactions. It is intended to be injected into the existing chain-provider/reconciliation boundary.

Configure `SOLANA_RPC_URL` with a trusted HTTPS RPC endpoint. Local HTTP endpoints are accepted for development only. Production should use HTTPS and a provider with suitable rate limits and history retention.

Tests use HTTPX mock transport and do not contact mainnet. No live wallet or transaction has been exercised.
