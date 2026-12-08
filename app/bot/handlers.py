from telegram import Update
from telegram.ext import ContextTypes


TERMS_TEXT = (
    "GUARDX is a Solana trading bot. The wallet is operator-controlled, "
    "and all funds can be lost. Transactions may fail or execute at unexpected prices. "
    "GUARDX does not promise profit or guaranteed exits.\n\n"
    "Wallet creation and trading are not enabled in this build."
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            f"Welcome to GUARDX.\n\n{TERMS_TEXT}\n\n"
            "Use /help to see the commands currently available."
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "Available commands:\n"
            "/start — product overview and risk notice\n"
            "/help — this message\n\n"
            "Trading, wallet, positions, orders, copytrade, referrals, and sniping "
            "remain hidden until their implementation and safety gates are complete."
        )


async def health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "GUARDX bot process is responding. Trading is disabled."
        )
