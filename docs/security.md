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