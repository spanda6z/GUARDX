# Security gates

- Operator-controlled wallets mean user funds are controlled by the operator; disclose this during onboarding.
- Never log or commit secrets. Rotate any exposed credential.
- Restrict Privy signing policies where supported.
- Every money-moving action must be idempotent, persisted, and audited.
- Reconcile unknown transaction outcomes before retrying.
- Rate-limit users; back up the database.
- PINs: store only salted slow hashes, lock after repeated failures, and never retain PIN chat messages.
- Newly used withdrawal addresses require a delay; withdrawal requires explicit confirmation and fee review.
- Pause buys during service outages while preserving sell and withdrawal paths where possible.
- Independent security review and legal advice, including Nigeria SEC rules and users' jurisdictions, are prerequisites to public launch.
- Trade action keys must have a database-enforced unique constraint; never rely on an in-process lock for idempotency.
- Keep `reserved` and `submitted` actions durable across restarts. A timeout is an unknown outcome, not permission to resubmit; reconcile the original signature first.
- Use PostgreSQL in production. `create_schema()` is a development bootstrap only; use reviewed, versioned migrations for deployed environments.
