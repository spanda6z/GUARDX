# Privy wallet provider

GUARDX now includes a Privy wallet-creation adapter using the Privy REST API.

- Uses HTTP Basic authentication with the Privy app ID and app secret.
- Creates Solana wallets with a configured `owner_id`.
- Derives a stable, opaque external ID from the Telegram user ID.
- Looks up the external ID before creating and after an ambiguous create failure, avoiding blind duplicate creation attempts.
- Does not export private keys or place signing material in GUARDX.

## Required configuration

Set `PRIVY_APP_ID`, `PRIVY_APP_SECRET`, and `PRIVY_OWNER_ID`. The owner ID must be created and reviewed in the Privy dashboard and must represent the intended authorization owner for this service. Do not guess or reuse an unrelated user ID.

The adapter is not yet a complete signing integration. Solana signing requires the wallet's authorization configuration and signed authorization context; GUARDX does not bypass those controls. Balance reads remain the responsibility of the Solana RPC adapter.

Tests use mocked HTTP responses only. No Privy account or real wallet was accessed.
