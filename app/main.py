import logging

from telegram.ext import Application, CommandHandler

from app.bot.handlers import health, help_command, start, wallet_command
from app.config import settings
from app.db.session import build_engine, build_session_factory
from app.db.wallet_repository import SqlWalletRepository
from app.services.wallet_vault import WalletVault

logger = logging.getLogger(__name__)


async def on_startup(application: Application) -> None:
    if settings.database_url:
        engine = build_engine()
        application.bot_data["database_engine"] = engine
        application.bot_data["wallet_repository"] = SqlWalletRepository(
            build_session_factory(engine)
        )
    if settings.wallet_encryption_key:
        application.bot_data["wallet_vault"] = WalletVault(settings.wallet_encryption_key)
    else:
        application.bot_data["wallet_vault"] = None
        logger.warning("Wallet creation disabled: WALLET_ENCRYPTION_KEY is not configured.")


async def on_shutdown(application: Application) -> None:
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
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("wallet", wallet_command))
    application.add_handler(CommandHandler("health", health))
    return application


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # HTTPX logs full Telegram API URLs at INFO, which contain the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    build_application().run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
