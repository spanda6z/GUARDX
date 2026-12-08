# Auto-Protect monitor runner

`AutoProtectMonitor` is a one-pass evaluator/executor. A host process can
schedule it with `AutoProtectMonitorRunner`, which runs passes serially,
supports graceful shutdown, and keeps running after provider or callback
failures. Report/error callbacks are the integration points for Telegram
notifications and operational alerting.

The runner is deliberately not started by the Telegram bot bootstrap. A
deployment must explicitly construct it with production RPC, Jupiter, SOL/USD,
wallet, persistence, coordinator and trade-executor dependencies, then call
`start()` during host startup and `stop()` during shutdown. Keep trading
paused until the independent release gates in the implementation plan are met.
