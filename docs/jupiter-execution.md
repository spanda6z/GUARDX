# Jupiter Swap API v2 execution boundary

GUARDX now has a separate order/sign/execute adapter for Jupiter's Meta-Aggregator flow.

1. The adapter requests `GET /swap/v2/order` with the user's wallet address as `taker`.
2. It requires a non-empty base64 transaction and Jupiter `requestId`; quote-only responses are rejected.
3. It delegates transaction signing to an injected `WalletTransactionSigner`, identified by the Privy provider wallet ID.
4. It sends the signed transaction and original `requestId` to `POST /swap/v2/execute`.
5. It returns a submitted transaction only when Jupiter responds with `status: Success` and a signature. GUARDX's Solana RPC reconciler still independently waits for finalized status before settlement.

## Safety boundary

- The adapter does not hold, export, or log private keys.
- The Privy signing bridge uses Solana Keychain's maintained Privy transaction signer. The application injects a wallet-ID-to-signer resolver and a wallet-ID-to-address resolver; the bridge verifies the signer public key matches the reserved wallet before signing.
- `SqlPrivySignerFactory` looks up the provider wallet ID in the persisted wallet table and refuses missing, inactive, or incomplete records before initializing Solana Keychain. It accepts an injected `PrivyAuthorizationConfig` resolver for authorization-key-protected wallets; authorization material is not stored in the general settings model. GUARDX does not substitute the app secret for wallet authorization.
- Any ambiguous exception during signing or execution keeps the durable trade action reserved. The reconciler does not blindly resubmit; unresolved actions are quarantined for manual review.
- The signing bridge verifies the returned transaction is fully signed and base64-encoded before it is passed to Jupiter.
- Live trading remains paused. Tests use mocked Jupiter responses and fake signers; they do not contact Privy/Jupiter or submit a real transaction.


## Runtime composition

`app.services.trade_runtime.build_trade_runtime` composes the SQL wallet/trade
repositories, persisted-wallet Privy signer factory, Jupiter v2 adapter, and
Solana RPC provider. Its default policy is paused with mainnet execution disabled;
the caller must explicitly supply a live-enabling policy, and every trade still
requires per-request user confirmation. The Telegram bootstrap does not activate
this runtime automatically.

The integration test exercises the full mocked order → Privy-signing bridge →
Jupiter execute → finalized RPC settlement path against SQLite. It does not
contact Privy, Jupiter, or a real Solana RPC endpoint.
