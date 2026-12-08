# GUARDX wallet custody and import

GUARDX-managed wallets are custodial in practice: the service can decrypt a
user's key and sign transactions. Compromise of the application, runtime, or
encryption key can expose wallet funds.

## Key handling

- One wallet reservation is associated with each Telegram user ID.
- Generated and imported Solana keypairs are encrypted with AES-256-GCM.
- WALLET_ENCRYPTION_KEY is a base64-encoded random 32-byte key stored only
  as a Railway secret or dedicated KMS in a hardened deployment.
- The database stores ciphertext, nonce, key version, source, and public
  address. It must never store plaintext secret keys.
- Authenticated data binds ciphertext to Telegram user ID, public address,
  and encryption version. Moving ciphertext to another user record fails.
- Decryption must happen only inside an authorized signing operation. Never
  log key material, pass it to Telegram, put it in URLs, or send it to analytics.

## Import safety

The vault supports importing a base58-encoded 64-byte Solana secret key, but
only from a trusted authenticated import channel. Do not paste a private key
or seed phrase into a Telegram chat. Telegram is not an appropriate secret
entry channel. A separate HTTPS import page with authenticated short-lived
sessions and strict no-logging/no-analytics controls is required before
enabling user imports.

## Operational gates

- Run reviewed Alembic migrations before using encrypted wallet columns.
- Set WALLET_ENCRYPTION_KEY before enabling wallet creation or import.
- Back up the encryption key separately from the database. Losing it makes
  encrypted wallets unrecoverable; exposing it can compromise every wallet.
- Keep TRADING_PAUSED=true. Wallet custody work does not enable trading.
- Do not accept deposits or real funds until independent security review,
  recovery/rotation procedures, and end-to-end tests are complete.
