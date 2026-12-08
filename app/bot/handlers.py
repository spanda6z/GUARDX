from telegram import Update
from telegram.constants import ChatType
from telegram.ext import ContextTypes

from app.db.wallet_repository import SqlWalletRepository
from app.services.wallet_vault import WalletVault

TERMS_TEXT = (
    "GUARDX is a Solana trading bot. Wallets are managed by GUARDX, "
    "which can access keys to sign transactions. All funds can be lost. "
    "Transactions may fail or execute at unexpected prices. "
    "GUARDX does not promise profit or guaranteed exits."
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            f"Welcome to GUARDX.\n\n{TERMS_TEXT}\n\n"
            "Use /wallet to create a new wallet. Secure import is being prepared."
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "Available commands:\n"
            "/start — product overview and custody notice\n"
            "/help — this message\n"
            "/wallet — create or view your GUARDX wallet\n"
            "/health — bot process status\n\n"
            "Importing an existing wallet will be provided through a secure "
            "HTTPS page, not through Telegram messages. Trading remains disabled."
        )


async def wallet_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat
    if not message or not user:
        return
    if chat is None or chat.type != ChatType.PRIVATE:
        await message.reply_text("For privacy, use /wallet in a private chat with GUARDX.")
        return

    repo: SqlWalletRepository | None = context.application.bot_data.get("wallet_repository")
    vault: WalletVault | None = context.application.bot_data.get("wallet_vault")
    if repo is None or vault is None:
        await message.reply_text(
            "Wallet creation is temporarily unavailable while secure storage is configured. "
            "No wallet has been created."
        )
        return

    user_id = str(user.id)
    try:
        existing = await repo.get_for_user(user_id)
    except Exception:
        await message.reply_text("Wallet storage is temporarily unavailable. Please try later.")
        return

    if existing is not None:
        if existing.status == "active" and existing.address:
            await message.reply_text(
                f"Your GUARDX Solana wallet is already set up:\n"
                f"{existing.address}\n\n"
                "Your private key is encrypted and is never sent in Telegram."
            )
        else:
            await message.reply_text(
                "Your wallet setup is pending review. Please contact support; "
                "do not retry or send private keys in chat."
            )
        return

    try:
        reserved = await repo.reserve_for_user(user_id)
    except Exception:
        await message.reply_text("Wallet storage is temporarily unavailable. Please try later.")
        return

    if not reserved:
        try:
            existing = await repo.get_for_user(user_id)
        except Exception:
            existing = None
        if existing and existing.status == "active" and existing.address:
            await message.reply_text(f"Your GUARDX Solana wallet:\n{existing.address}")
        else:
            await message.reply_text("A wallet setup is already in progress for your account.")
        return

    try:
        encrypted = vault.generate(user_id)
        await repo.attach_encrypted_wallet(user_id, encrypted)
    except Exception:
        try:
            await repo.mark_provisioning_error(
                user_id, "Wallet provisioning failed; manual review required."
            )
        except Exception:
            pass
        await message.reply_text(
            "Wallet setup could not be completed safely. No private key was sent or displayed. "
            "Please contact support before retrying."
        )
        return

    await message.reply_text(
        "Your GUARDX Solana wallet has been created.\n\n"
        f"Public address:\n{encrypted.address}\n\n"
        "Your private key is encrypted at rest and will never be sent in Telegram. "
        "Do not deposit funds yet: wallet custody and signing are still undergoing "
        "security testing. Live trading is disabled."
    )


async def health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "GUARDX bot process is responding. Trading is disabled."
        )
