import asyncio
import logging
from decimal import Decimal

from telegram import BotCommand
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from app.bot.handlers import (
    basic_command,
    buy_callback,
    buy_confirm_callback,
    health,
    help_command,
    incoming_message,
    menu_callback,
    menu_command,
    navigation_callback,
    positions_command,
    sell_callback,
    sell_confirm_callback,
    start,
    token_callback,
    wallet_command,
    wallet_open_callback,
)
from app.config import settings
from app.db.position_repository import SqlPositionRepository
from app.db.session import build_engine, build_session_factory
from app.db.trade_repository import SqlTradeRepository
from app.db.wallet_repository import SqlWalletRepository
from app.providers.jupiter_swap import JupiterV2SwapProvider
from app.providers.solana_rpc import SolanaRpcProvider
from app.services.local_wallet_signer import LocalWalletTransactionSigner
from app.services.reconciliation_worker import run_reconciliation_worker
from app.services.trade_reconciliation import TradeReconciler
from app.services.trading import TradeExecutor, TradePolicy
from app.services.wallet_vault import WalletVault

logger = logging.getLogger(__name__)


async def on_startup(application: Application) -> None:
    await application.bot.set_my_commands([
        BotCommand("start", "Open GUARDX"),
        BotCommand("buy", "Inspect a token / buy & sell"),
        BotCommand("positions", "View positions"),
        BotCommand("orders", "View orders"),
        BotCommand("wallet", "Create or view your wallet"),
        BotCommand("settings", "Trading settings"),
        BotCommand("referral", "Referral program"),
        BotCommand("help", "Get help"),
        BotCommand("pause", "Pause trading"),
    ])
    sessions = None
    if settings.database_url:
        engine = build_engine()
        sessions = build_session_factory(engine)
        application.bot_data["database_engine"] = engine
        application.bot_data["wallet_repository"] = SqlWalletRepository(sessions)
        application.bot_data["trade_repository"] = SqlTradeRepository(sessions)
        application.bot_data["position_repository"] = SqlPositionRepository(sessions)

    # Reconciliation is read-only with respect to signing/broadcasting and must run
    # even while trading is paused or the wallet encryption key is unavailable.
    if sessions is not None and settings.solana_rpc_url:
        chain_provider = SolanaRpcProvider(settings.solana_rpc_url)
        application.bot_data["solana_rpc"] = chain_provider
        reconciler = TradeReconciler(
            application.bot_data["trade_repository"], chain_provider
        )
        application.bot_data["reconciliation_task"] = asyncio.create_task(
            run_reconciliation_worker(reconciler, interval_seconds=30, batch_size=100),
            name="guardx-trade-reconciliation",
        )

    if settings.wallet_encryption_key:
        vault = WalletVault(settings.wallet_encryption_key)
        application.bot_data["wallet_vault"] = vault
    else:
        vault = None
        application.bot_data["wallet_vault"] = None
        logger.warning("Wallet creation disabled: WALLET_ENCRYPTION_KEY is not configured.")

    wallet_repository = application.bot_data.get("wallet_repository")
    if (
        sessions is not None
        and wallet_repository is not None
        and vault is not None
        and settings.solana_rpc_url
    ):
        signer = LocalWalletTransactionSigner(wallet_repository, vault)
        swap_provider = JupiterV2SwapProvider(signer, api_key=settings.jupiter_api_key)
        trade_executor = TradeExecutor(
            swap_provider,
            application.bot_data["solana_rpc"],
            application.bot_data["trade_repository"],
            TradePolicy(
                # Deliberately hard-disabled pending security review and end-to-end tests.
                trading_paused=True,
                mainnet_enabled=False,
                max_input_amount=int(
                    Decimal(str(settings.operator_max_buy_sol)) * Decimal(1_000_000_000)
                ),
            ),
        )
        application.bot_data["swap_provider"] = swap_provider
        application.bot_data["trade_executor"] = trade_executor
        logger.info("Trade dependencies wired; live execution remains hard-disabled.")


async def on_shutdown(application: Application) -> None:
    task = application.bot_data.get("reconciliation_task")
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    swap_provider = application.bot_data.get("swap_provider")
    if swap_provider is not None:
        await swap_provider.close()
    engine = application.bot_data.get("database_engine")
    if engine is not None:
        await engine.dispose()


def build_application() -> Application:
    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN is required to start the Telegram bot.")
    application = (
        Application.builder()
        .token(settings.bot_token)
        .post_init(on_startup)
        .post_shutdown(on_shutdown)
        .build()
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("buy", basic_command))
    application.add_handler(CommandHandler("positions", positions_command))
    application.add_handler(CommandHandler("orders", basic_command))
    application.add_handler(CommandHandler("settings", basic_command))
    application.add_handler(CommandHandler("referral", basic_command))
    application.add_handler(CommandHandler("pause", basic_command))
    application.add_handler(CommandHandler("menu", menu_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("wallet", wallet_command))
    application.add_handler(CommandHandler("health", health))
    application.add_handler(CallbackQueryHandler(wallet_open_callback, pattern=r"^wallet:open$"))
    application.add_handler(CallbackQueryHandler(menu_callback, pattern=r"^menu:"))
    application.add_handler(CallbackQueryHandler(navigation_callback, pattern=r"^nav:"))
    application.add_handler(CallbackQueryHandler(buy_confirm_callback, pattern=r"^buy:confirm$"))
    application.add_handler(CallbackQueryHandler(buy_callback, pattern=r"^buy:(0\.05|0\.1|0\.5|custom)$"))
    application.add_handler(CallbackQueryHandler(sell_confirm_callback, pattern=r"^sell:confirm$"))
    application.add_handler(CallbackQueryHandler(sell_callback, pattern=r"^sell:(25|50|100)$"))
    application.add_handler(CallbackQueryHandler(token_callback, pattern=r"^token:"))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, incoming_message))
    return application


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # HTTPX logs full Telegram API URLs at INFO, which contain the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    build_application().run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
