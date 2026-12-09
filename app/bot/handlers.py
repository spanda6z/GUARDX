from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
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


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("👛 Wallet", callback_data="menu:wallet"),
            InlineKeyboardButton("📊 Trading", callback_data="menu:trading"),
        ],
        [
            InlineKeyboardButton("🛡 Auto-Protect", callback_data="menu:protect"),
            InlineKeyboardButton("💼 Portfolio", callback_data="menu:portfolio"),
        ],
        [
            InlineKeyboardButton("⚙️ Settings", callback_data="menu:settings"),
            InlineKeyboardButton("❔ Help", callback_data="menu:help"),
        ],
        [InlineKeyboardButton("⚡ System Status", callback_data="menu:status")],
    ])


WELCOME_TEXT = (
    "🛡️ *Welcome to GUARDX*\n"
    "Your Solana trading assistant with security-first controls.\n\n"
    "Choose an option below to get started.\n\n"
    "⚠️ Trading is currently disabled. Do not deposit funds until "
    "wallet custody and signing have passed security review."
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            f"{WELCOME_TEXT}\n\n{TERMS_TEXT}",
            reply_markup=main_menu(),
            parse_mode="Markdown",
        )


async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "🛡️ *GUARDX Main Menu*\nSelect a section:",
            reply_markup=main_menu(),
            parse_mode="Markdown",
        )


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None:
        return
    await query.answer()
    section = (query.data or "").partition(":")[2]

    responses = {
        "wallet": (
            "👛 *Wallet*\nCreate or view your GUARDX Solana wallet with /wallet. "
            "Private keys are never sent in Telegram. Secure wallet import is not available yet. "
            "Do not deposit funds while custody and signing are under review."
        ),
        "trading": (
            "📊 *Trading*\nLive trading is disabled. Buy and sell execution are not available yet. "
            "No real orders will be placed."
        ),
        "protect": (
            "🛡 *Auto-Protect*\nAuto-Protect controls are not active yet. "
            "No automated exits or protection rules are running."
        ),
        "portfolio": (
            "💼 *Portfolio*\nPortfolio balances and positions are not connected yet. "
            "No figures are displayed rather than showing simulated data."
        ),
        "settings": (
            "⚙️ *Settings*\nTrading is paused by default. Risk limits and execution settings "
            "will be available after the trading engine and wallet security are verified."
        ),
        "help": (
            "❔ *Help*\n/wallet — create or view your wallet\n"
            "/menu — open this menu\n/help — command guide\n/health — bot process status\n\n"
            "Never send a seed phrase or private key in Telegram."
        ),
        "status": (
            "⚡ *System Status*\nBot commands: available\n"
            "Live trading: disabled\nWallet signing: not cleared for production\n"
            "Portfolio data: not connected\n"
            "Funding: do not deposit funds yet."
        ),
    }
    text = responses.get(section, "Unknown menu option. Use /menu to reopen the menu.")
    if query.message:
        await query.message.reply_text(
            text, reply_markup=main_menu(), parse_mode="Markdown"
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "Available commands:\\n"
            "/start — product overview and custody notice\\n"
            "/menu — open the GUARDX menu\\n"
            "/help — this message\\n"
            "/wallet — create or view your GUARDX wallet\\n"
            "/health — bot process status\\n\\n"
            "Importing an existing wallet will be provided through a secure "
            "HTTPS page, not through Telegram messages. Trading remains disabled.",
            reply_markup=main_menu(),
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
                f"Your GUARDX Solana wallet is already set up:\\n"
                f"{existing.address}\\n\\n"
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
            await message.reply_text(f"Your GUARDX Solana wallet:\\n{existing.address}")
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
        "Your GUARDX Solana wallet has been created.\\n\\n"
        f"Public address:\\n{encrypted.address}\\n\\n"
        "Your private key is encrypted at rest and will never be sent in Telegram. "
        "Do not deposit funds yet: wallet custody and signing are still undergoing "
        "security testing. Live trading is disabled."
    )


async def health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "GUARDX bot process is responding. Trading is disabled.",
            reply_markup=main_menu(),
        )
