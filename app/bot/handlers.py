from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import base58
import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatType
from telegram.ext import ContextTypes
from telegram.helpers import escape_markdown

from app.config import settings
from app.db.wallet_repository import SqlWalletRepository
from app.providers.jupiter import JupiterV2QuoteClient
from app.providers.solana_rpc import SolanaRpcProvider
from app.services.trading import TradeRejected, TradeRequest
from app.services.wallet_vault import WalletVault

logger = logging.getLogger(__name__)
SOL_MINT = "So11111111111111111111111111111111111111112"
DEXSCREENER_TOKEN_URL = "https://api.dexscreener.com/latest/dex/tokens/{}"

TERMS_TEXT = (
    "GUARDX is a Solana trading bot. Wallets are managed by GUARDX, "
    "which can access keys to sign transactions. All funds can be lost. "
    "Transactions may fail or execute at unexpected prices. "
    "GUARDX does not promise profit or guaranteed exits."
)


def _nav_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ Back", callback_data="nav:back"),
        InlineKeyboardButton("🏠 Menu", callback_data="nav:home"),
    ]])


def main_menu() -> InlineKeyboardMarkup:
    # Only ship controls with a working handler. Other product modules stay hidden.
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🟢 Buy & Sell", callback_data="menu:trade")],
        [InlineKeyboardButton("👛 Wallet", callback_data="menu:wallet"),
         InlineKeyboardButton("📊 Positions", callback_data="menu:positions")],
        [InlineKeyboardButton("❔ Help", callback_data="menu:help"),
         InlineKeyboardButton("🔄 Refresh", callback_data="nav:home")],
    ])


WELCOME_TEXT = (
    "🛡️ *GUARDX* — Solana trading\n\n"
    "Balance: Unknown\n"
    "Wallet: not connected\n\n"
    "Paste a Solana token address to inspect it."
)


async def _dashboard_text(context: ContextTypes.DEFAULT_TYPE, user_id: str | None) -> str:
    address = None
    balance = "Unknown"
    repository: SqlWalletRepository | None = context.application.bot_data.get("wallet_repository")
    if repository is not None and user_id:
        try:
            wallet = await repository.get_for_user(user_id)
            if wallet and wallet.status == "active" and wallet.address:
                address = wallet.address
        except Exception:
            logger.exception("Could not load dashboard wallet")
    if address and settings.solana_rpc_url:
        try:
            rpc = context.application.bot_data.get("solana_rpc")
            if rpc is None:
                rpc = SolanaRpcProvider(settings.solana_rpc_url)
                context.application.bot_data["solana_rpc"] = rpc
            lamports = await rpc.get_sol_balance_lamports(address)
            balance = f"{Decimal(lamports) / Decimal(1_000_000_000):.4f} SOL"
        except Exception:
            logger.exception("Could not load dashboard SOL balance")
    short_address = f"{address[:5]}…{address[-4:]}" if address else "not connected"
    return (
        "🛡️ *GUARDX* — Solana trading\n\n"
        f"Balance: {balance}\n"
        "Wallet: `" + short_address + "`\n\n"
        "Paste a token address to inspect it."
    )


def _valid_mint(value: str) -> bool:
    if not 32 <= len(value) <= 44:
        return False
    try:
        return len(base58.b58decode(value)) == 32
    except (ValueError, TypeError):
        return False


def _fmt_usd(value: object) -> str:
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return "Unknown"
        if number >= 1:
            return f"${number:,.4f}"
        if number > 0:
            return f"${number:.8f}"
    except (InvalidOperation, ValueError, TypeError):
        pass
    return "Unknown"


def _fmt_pair_age(value: object) -> str:
    try:
        created_ms = int(value)
        created = datetime.fromtimestamp(created_ms / 1000, tz=UTC)
        age_seconds = int((datetime.now(UTC) - created).total_seconds())
        if age_seconds < 0:
            return "Unknown"
        if age_seconds < 3600:
            return f"{max(1, age_seconds // 60)}m"
        if age_seconds < 86400:
            return f"{age_seconds // 3600}h"
        return f"{age_seconds // 86400}d"
    except (ValueError, TypeError, OverflowError, OSError):
        return "Unknown"


def _fmt_compact(value: object) -> str:
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return "Unknown"
        for threshold, suffix in ((Decimal(1_000_000_000), "B"),
                                  (Decimal(1_000_000), "M"),
                                  (Decimal(1_000), "K")):
            if number >= threshold:
                return f"${number / threshold:.2f}{suffix}"
        return f"${number:,.0f}"
    except (InvalidOperation, ValueError, TypeError):
        return "Unknown"


def _pair_liquidity_usd(pair: dict[str, object]) -> float:
    liquidity = pair.get("liquidity")
    if not isinstance(liquidity, dict):
        return 0.0
    try:
        return max(0.0, float(liquidity.get("usd") or 0))
    except (TypeError, ValueError):
        return 0.0


async def _fetch_token_data(mint: str) -> dict[str, object] | None:
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
        response = await client.get(DEXSCREENER_TOKEN_URL.format(mint))
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict):
        return None
    raw_pairs = payload.get("pairs")
    if not isinstance(raw_pairs, list):
        return None
    pairs = [
        pair for pair in raw_pairs
        if isinstance(pair, dict) and pair.get("chainId") == "solana"
    ]
    if not pairs:
        return None
    # Highest-liquidity pair avoids selecting a dust pool as the token's headline market.
    pairs.sort(key=_pair_liquidity_usd, reverse=True)
    return pairs[0]


async def _token_card(update: Update, context: ContextTypes.DEFAULT_TYPE, mint: str) -> None:
    message = update.effective_message
    if not message:
        return
    context.user_data["last_token_mint"] = mint
    try:
        pair = await _fetch_token_data(mint)
    except (httpx.HTTPError, ValueError, TypeError):
        logger.exception("Token market-data lookup failed")
        pair = None

    token_balance_raw = 0
    user_balance_text = "Unknown"
    wallet_repository: SqlWalletRepository | None = context.application.bot_data.get("wallet_repository")
    if wallet_repository is not None and update.effective_user and settings.solana_rpc_url:
        try:
            wallet = await wallet_repository.get_for_user(str(update.effective_user.id))
            if wallet and wallet.status == "active" and wallet.address:
                rpc = context.application.bot_data.get("solana_rpc")
                if rpc is None:
                    rpc = SolanaRpcProvider(settings.solana_rpc_url)
                    context.application.bot_data["solana_rpc"] = rpc
                token_balance_raw = await rpc.get_token_balance_raw(wallet.address, mint)
                decimals = await rpc.get_token_decimals(mint)
                balance_amount = Decimal(token_balance_raw) / (Decimal(10) ** decimals)
                user_balance_text = f"{balance_amount:,.{min(decimals, 8)}f} tokens"
        except Exception:
            logger.exception("Could not read user's on-chain token balance")

    if pair is None:
        text = (
            "🪙 *Token lookup*\n"
            f"CA: `{mint}`\n\n"
            "Market data: Unknown\n"
            "Liquidity: Unknown\n"
            "Market cap: Unknown\n"
            "Price / 5m / 1h: Unknown\n"
            "Mint authority: Unknown\n"
            "Freeze authority: Unknown\n"
            "Top holders / dev holdings: Unknown\n"
            f"Your balance: {user_balance_text}\n\n"
            "No verified market pair was returned. This is not a safety assessment."
        )
    else:
        base = pair.get("baseToken")
        base = base if isinstance(base, dict) else {}
        changes = pair.get("priceChange")
        changes = changes if isinstance(changes, dict) else {}
        liquidity = pair.get("liquidity")
        liquidity = liquidity if isinstance(liquidity, dict) else {}
        token_name = escape_markdown(str(base.get("name") or "Unknown"), version=1)
        token_symbol = escape_markdown(str(base.get("symbol") or "Unknown"), version=1)
        change_5m = changes.get("m5") if changes.get("m5") is not None else "Unknown"
        change_1h = changes.get("h1") if changes.get("h1") is not None else "Unknown"
        text = (
            "🪙 *Token overview*\n"
            f"{token_name} ({token_symbol})\n"
            f"CA: `{mint}`\n\n"
            f"Price: {_fmt_usd(pair.get('priceUsd'))}\n"
            f"Market cap: {_fmt_compact(pair.get('marketCap') or pair.get('fdv'))}\n"
            f"Liquidity: {_fmt_compact(liquidity.get('usd'))}\n"
            f"5m: {change_5m}%  |  1h: {change_1h}%\n"
            f"Pair age: {_fmt_pair_age(pair.get('pairCreatedAt'))}\n"
            "Mint authority: Unknown\n"
            "Freeze authority: Unknown\n"
            "Top holders / dev holdings: Unknown\n"
            f"Your balance: {user_balance_text}\n"
            "Auto-Protect: Off\n\n"
            "Market data source: DexScreener. Authority and holder checks are not connected."
        )
    keyboard_rows = [
        [
            InlineKeyboardButton("Buy 0.05 SOL", callback_data="buy:0.05"),
            InlineKeyboardButton("Buy 0.1 SOL", callback_data="buy:0.1"),
            InlineKeyboardButton("Buy 0.5 SOL", callback_data="buy:0.5"),
        ],
        [InlineKeyboardButton("Buy custom SOL", callback_data="buy:custom")],
    ]
    if token_balance_raw > 0:
        keyboard_rows.append([
            InlineKeyboardButton("Sell 25%", callback_data="sell:25"),
            InlineKeyboardButton("Sell 50%", callback_data="sell:50"),
            InlineKeyboardButton("Sell 100%", callback_data="sell:100"),
        ])
    keyboard_rows.extend([
        [InlineKeyboardButton("🔄 Refresh", callback_data="token:refresh")],
        [InlineKeyboardButton("⬅️ Back", callback_data="nav:back"),
         InlineKeyboardButton("🏠 Menu", callback_data="nav:home")],
    ])
    keyboard = InlineKeyboardMarkup(keyboard_rows)
    await message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")



async def _positions_report(context: ContextTypes.DEFAULT_TYPE, user_id: str) -> str:
    repository: SqlWalletRepository | None = context.application.bot_data.get("wallet_repository")
    if repository is None or not settings.solana_rpc_url:
        return "📊 Positions\nOn-chain wallet data is not configured."
    try:
        wallet = await repository.get_for_user(user_id)
        if not wallet or wallet.status != "active" or not wallet.address:
            return "📊 Positions\nCreate your GUARDX wallet with /wallet first."
        rpc = context.application.bot_data.get("solana_rpc")
        if rpc is None:
            rpc = SolanaRpcProvider(settings.solana_rpc_url)
            context.application.bot_data["solana_rpc"] = rpc
        holdings = await rpc.get_token_holdings(wallet.address)
    except Exception:
        logger.exception("On-chain positions lookup failed")
        return "📊 Positions\nOn-chain balances are unavailable right now. Values are not estimated."
    if not holdings:
        return "📊 *Positions*\nNo non-zero SPL token balances found in this wallet."

    semaphore = asyncio.Semaphore(5)

    async def lookup_market(mint: str) -> dict[str, object] | None:
        async with semaphore:
            try:
                return await _fetch_token_data(mint)
            except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                logger.warning("Market value lookup failed for position mint %s", mint)
                return None

    visible_holdings = holdings[:15]
    markets = await asyncio.gather(
        *(lookup_market(mint) for mint, _, _ in visible_holdings)
    )
    lines = ["📊 *Positions* — on-chain balances", ""]
    for (mint, raw_amount, decimals), pair in zip(visible_holdings, markets, strict=True):
        amount = Decimal(raw_amount) / (Decimal(10) ** decimals)
        symbol = "Unknown"
        current_value = "Unknown"
        if pair is not None:
            base = pair.get("baseToken")
            if isinstance(base, dict) and base.get("symbol"):
                symbol = escape_markdown(str(base["symbol"]), version=1)
            try:
                price = Decimal(str(pair.get("priceUsd")))
                value = amount * price
                if price.is_finite() and price > 0:
                    current_value = _fmt_usd(value)
            except (InvalidOperation, ValueError, TypeError):
                pass
        lines.extend([
            f"{symbol}: {amount:,.{min(decimals, 8)}f}",
            f"CA: `{mint}`",
            f"Current value: {current_value}",
            "Cost basis / P&L: Unknown",
            "",
        ])
    if len(holdings) > 15:
        lines.append(f"Showing 15 of {len(holdings)} token balances.")
    lines.append("P&L will appear only after verified trade fills are connected.")
    return "\n".join(lines)

async def positions_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    if not message or not user:
        return
    if update.effective_chat is None or update.effective_chat.type != ChatType.PRIVATE:
        await message.reply_text("For privacy, view positions in a private chat with GUARDX.")
        return
    await message.reply_text(
        await _positions_report(context, str(user.id)),
        reply_markup=_nav_keyboard(),
        parse_mode="Markdown",
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        dashboard = await _dashboard_text(
            context, str(update.effective_user.id) if update.effective_user else None
        )
        await update.effective_message.reply_text(
            f"{dashboard}\n\n{TERMS_TEXT}",
            reply_markup=main_menu(),
            parse_mode="Markdown",
        )


async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        dashboard = await _dashboard_text(
            context, str(update.effective_user.id) if update.effective_user else None
        )
        await update.effective_message.reply_text(
            dashboard, reply_markup=main_menu(), parse_mode="Markdown"
        )


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None:
        return
    await query.answer()
    section = (query.data or "").partition(":")[2]
    responses = {
        "wallet": (
            "👛 *Wallet*\nUse /wallet to create or view your GUARDX Solana wallet. "
            "Private keys are never sent in Telegram. Do not deposit funds yet; "
            "signing and recovery are not production-ready."
        ),
        "trade": (
            "🟢 *Buy & Sell*\nPaste a Solana token mint address in this chat. "
            "GUARDX will show the token overview first. No order is placed from a pasted address.\n\n"
            "Live swaps are currently disabled; buy and sell confirmation will appear "
            "only after the execution and signing path is production-tested."
        ),
        "settings": (
            "⚙️ *Settings*\nTrading is paused. Slippage, buy amounts and execution "
            "preferences will be configurable when live trading is enabled."
        ),
        "help": (
            "❔ *Help*\n/start — open GUARDX\n/buy — buy & sell entry\n"
            "/positions — positions\n/orders — orders\n/wallet — wallet\n"
            "/settings — settings\n/help — help\n/pause — pause trading\n\n"
            "Paste a token mint to inspect it. A pasted address never triggers a buy."
        ),
    }
    if section == "positions" and query.message:
        await query.message.reply_text(
            await _positions_report(context, str(query.from_user.id)),
            reply_markup=_nav_keyboard(),
            parse_mode="Markdown",
        )
        return
    if section == "wallet" and query.message:
        await query.message.reply_text(
            responses["wallet"],
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("👛 Create / View Wallet", callback_data="wallet:open")],
                [InlineKeyboardButton("⬅️ Back", callback_data="nav:back"),
                 InlineKeyboardButton("🏠 Menu", callback_data="nav:home")],
            ]),
            parse_mode="Markdown",
        )
        return
    body = responses.get(section, WELCOME_TEXT)
    if query.message:
        await query.message.reply_text(
            body, reply_markup=_nav_keyboard(), parse_mode="Markdown",
        )


async def navigation_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    dashboard = await _dashboard_text(context, str(query.from_user.id))
    if query.message:
        await query.message.reply_text(
            dashboard, reply_markup=main_menu(), parse_mode="Markdown"
        )


async def token_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    mint = context.user_data.get("last_token_mint")
    if mint and query.message:
        await _token_card(update, context, str(mint))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "Commands: /start /buy /positions /orders /wallet /settings /referral /help /pause",
            reply_markup=main_menu(),
        )


async def wallet_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not message or not user:
        return
    if chat is None or chat.type != ChatType.PRIVATE:
        await message.reply_text("For privacy, use /wallet in a private chat with GUARDX.")
        return
    repo: SqlWalletRepository | None = context.application.bot_data.get("wallet_repository")
    vault: WalletVault | None = context.application.bot_data.get("wallet_vault")
    if repo is None or vault is None:
        await message.reply_text("Wallet creation unavailable: secure storage is not configured.")
        return
    user_id = str(user.id)
    try:
        existing = await repo.get_for_user(user_id)
        if existing is not None:
            if existing.status == "active" and existing.address:
                await message.reply_text(f"Your GUARDX Solana wallet:\n`{existing.address}`")
            else:
                await message.reply_text("Wallet setup is pending manual review. Contact support.")
            return
        if not await repo.reserve_for_user(user_id):
            await message.reply_text("Wallet setup is already in progress.")
            return
        encrypted = vault.generate(user_id)
        await repo.attach_encrypted_wallet(user_id, encrypted)
    except Exception:
        logger.exception("Wallet provisioning failed")
        await message.reply_text("Wallet setup failed safely. No secret was sent to Telegram.")
        return
    await message.reply_text(
        "GUARDX wallet created.\n"
        f"Address: `{encrypted.address}`\n\n"
        "Do not deposit funds yet. Production signing and recovery are not enabled."
    )



async def wallet_open_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    await wallet_command(update, context)


async def basic_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    command = update.effective_message.text.split()[0].split("@")[0].lower() if update.effective_message and update.effective_message.text else ""
    messages = {
        "/buy": "Paste a Solana token address to inspect it. Live swaps are not enabled.",
        "/positions": "Positions are not connected to verified on-chain balance and fill data yet.",
        "/orders": "Limit orders are not available yet.",
        "/settings": "Settings are not available yet; trading remains paused.",
        "/referral": "Referral tracking is not available yet.",
        "/pause": "Trading is already paused. This safety lock cannot be disabled from Telegram.",
    }
    if update.effective_message:
        await update.effective_message.reply_text(messages.get(command, "This feature is not available yet."), reply_markup=main_menu())


async def incoming_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message or not message.text:
        return
    candidate = message.text.strip()
    if _valid_mint(candidate):
        context.user_data.pop("awaiting_custom_buy", None)
        await _token_card(update, context, candidate)
        return
    if context.user_data.pop("awaiting_custom_buy", False):
        try:
            amount_sol = Decimal(candidate)
        except InvalidOperation:
            await message.reply_text("Enter a numeric SOL amount, such as 0.25.")
            context.user_data["awaiting_custom_buy"] = True
            return
        maximum = Decimal(str(settings.operator_max_buy_sol))
        if not amount_sol.is_finite() or amount_sol < Decimal("0.01") or amount_sol > maximum:
            await message.reply_text(
                f"Amount must be between 0.01 and {maximum:g} SOL. No order was placed."
            )
            context.user_data["awaiting_custom_buy"] = True
            return
        mint = context.user_data.get("last_token_mint")
        if not mint:
            await message.reply_text("Paste a token mint address first.")
            return
        await _show_buy_review(message, context, str(mint), amount_sol)



async def health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        state = "PAUSED" if settings.trading_paused else "policy-configured"
        await update.effective_message.reply_text(
            "GUARDX process: online\n"
            f"Trading: {state}\n"
            "Live transaction signing: not enabled"
        )



async def _show_buy_review(message, context: ContextTypes.DEFAULT_TYPE, mint: str, amount_sol: Decimal) -> None:
    amount_lamports = int(amount_sol * Decimal(1_000_000_000))
    client = JupiterV2QuoteClient(api_key=settings.jupiter_api_key)
    try:
        quote = await client.get_quote(
            SOL_MINT, mint, amount_lamports, slippage_bps=100
        )
    except Exception:
        logger.exception("Jupiter quote preview failed")
        await message.reply_text(
            "Quote unavailable right now. No transaction was created or sent.",
            reply_markup=_nav_keyboard(),
        )
        return
    finally:
        await client.close()

    output_text = f"{quote.output_amount:,} raw token units"
    minimum_output_text = "Unknown"
    router = str(quote.route_payload.get("router") or "Unknown")
    fee_bps = quote.route_payload.get("feeBps")
    try:
        rpc = context.application.bot_data.get("solana_rpc")
        if rpc is None and settings.solana_rpc_url:
            rpc = SolanaRpcProvider(settings.solana_rpc_url)
            context.application.bot_data["solana_rpc"] = rpc
        if rpc is not None:
            decimals = await rpc.get_token_decimals(mint)
            divisor = Decimal(10) ** decimals
            output = Decimal(quote.output_amount) / divisor
            output_text = f"{output:,.{min(decimals, 8)}f} tokens"
            threshold = quote.route_payload.get("otherAmountThreshold")
            if threshold is not None:
                minimum = Decimal(str(threshold)) / divisor
                minimum_output_text = f"{minimum:,.{min(decimals, 8)}f} tokens"
    except Exception:
        logger.exception("Could not resolve output token decimals")

    context.user_data["pending_buy_review"] = {
        "mint": mint,
        "amount_sol": str(amount_sol),
        "output_amount": quote.output_amount,
    }
    review = (
        "🧾 *Buy quote review*\n"
        f"Input: {amount_sol} SOL\n"
        f"Expected output: {output_text}\n"
        f"Minimum output: {minimum_output_text}\n"
        f"Price impact: {quote.price_impact_pct:.3f}%\n"
        f"Router: {router} | Jupiter fee: {fee_bps if isinstance(fee_bps, int) else 'Unknown'} bps\n"
        "Slippage setting: 1.00%\n"
        "Network / account fees: Unknown\n\n"
        "This is a live quote preview only. GUARDX has not created or signed a transaction."
    )
    await message.reply_text(
        review,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("Confirm buy", callback_data="buy:confirm")],
            [InlineKeyboardButton("⬅️ Back", callback_data="nav:back"),
             InlineKeyboardButton("🏠 Menu", callback_data="nav:home")],
        ]),
        parse_mode="Markdown",
    )


async def buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    data = (query.data or "").split(":")
    if len(data) != 2:
        return
    mint = context.user_data.get("last_token_mint")
    if not mint:
        if query.message:
            await query.message.reply_text("Paste a token mint address first.", reply_markup=main_menu())
        return
    if data[1] == "custom":
        context.user_data["awaiting_custom_buy"] = True
        if query.message:
            await query.message.reply_text(
                f"Send the SOL amount to quote (0.01–{settings.operator_max_buy_sol:g} SOL). "
                "This only previews a quote; it does not place an order.",
                reply_markup=_nav_keyboard(),
            )
        return
    try:
        amount_sol = Decimal(data[1])
    except InvalidOperation:
        return
    if amount_sol not in {Decimal("0.05"), Decimal("0.1"), Decimal("0.5")}:
        return
    if query.message:
        await _show_buy_review(query.message, context, str(mint), amount_sol)


async def buy_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    pending = context.user_data.get("pending_buy_review")
    if not pending:
        if query.message:
            await query.message.reply_text("Quote expired. Refresh the token and request a new quote.")
        return
    user_id = str(query.from_user.id)
    repository: SqlWalletRepository | None = context.application.bot_data.get("wallet_repository")
    executor = context.application.bot_data.get("trade_executor")
    if repository is None or executor is None:
        if query.message:
            await query.message.reply_text(
                "Trading is not configured on this deployment. No transaction was created or sent.",
                reply_markup=_nav_keyboard(),
            )
        return
    try:
        wallet = await repository.get_for_user(user_id)
        if not wallet or wallet.status != "active" or not wallet.address:
            raise TradeRejected("Create your GUARDX wallet with /wallet before trading.")
        amount_lamports = int(Decimal(str(pending["amount_sol"])) * Decimal(1_000_000_000))
        request = TradeRequest(
            user_id=user_id,
            wallet_id=user_id,
            wallet_address=wallet.address,
            input_mint=SOL_MINT,
            output_mint=str(pending["mint"]),
            input_amount=amount_lamports,
            slippage_bps=100,
            action_key=uuid.uuid4().hex,
            side="buy",
            quoted_output_amount=int(pending["output_amount"]),
            user_confirmed=True,
        )
        result = await executor.execute(request)
        context.user_data.pop("pending_buy_review", None)
        if query.message:
            await query.message.reply_text(
                "✅ Buy confirmed on-chain.\n"
                f"Signature: `{result.signature}`\n"
                f"https://solscan.io/tx/{result.signature}",
                reply_markup=_nav_keyboard(),
            )
    except TradeRejected as exc:
        context.user_data.pop("pending_buy_review", None)
        if query.message:
            await query.message.reply_text(
                f"⛔ Order not executed: {exc}\nNo funds were moved.",
                reply_markup=_nav_keyboard(),
            )
    except Exception:
        logger.exception("Buy execution returned an uncertain result")
        context.user_data.pop("pending_buy_review", None)
        if query.message:
            await query.message.reply_text(
                "⚠️ Buy result is uncertain. Do not retry yet; GUARDX must reconcile the action "
                "against Jupiter and Solana before another order is allowed.",
                reply_markup=_nav_keyboard(),
            )



async def sell_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    parts = (query.data or "").split(":")
    if len(parts) != 2 or parts[1] not in {"25", "50", "100"}:
        return
    mint = context.user_data.get("last_token_mint")
    user = query.from_user
    repository: SqlWalletRepository | None = context.application.bot_data.get("wallet_repository")
    if not mint or repository is None or not settings.solana_rpc_url:
        if query.message:
            await query.message.reply_text("Wallet or token balance data is unavailable. No sale was prepared.")
        return
    try:
        wallet = await repository.get_for_user(str(user.id))
        if not wallet or wallet.status != "active" or not wallet.address:
            raise ValueError("No active GUARDX wallet")
        rpc = context.application.bot_data.get("solana_rpc")
        if rpc is None:
            rpc = SolanaRpcProvider(settings.solana_rpc_url)
            context.application.bot_data["solana_rpc"] = rpc
        balance_raw = await rpc.get_token_balance_raw(wallet.address, str(mint))
        decimals = await rpc.get_token_decimals(str(mint))
        sell_raw = balance_raw * int(parts[1]) // 100
        if sell_raw <= 0:
            raise ValueError("No token balance available to sell")
        client = JupiterV2QuoteClient(api_key=settings.jupiter_api_key)
        try:
            quote = await client.get_quote(
                str(mint), SOL_MINT, sell_raw, slippage_bps=100
            )
        finally:
            await client.close()
    except Exception:
        logger.exception("Sell quote preview failed")
        if query.message:
            await query.message.reply_text(
                "Could not prepare a verified sell quote. No transaction was created or sent.",
                reply_markup=_nav_keyboard(),
            )
        return

    divisor = Decimal(10) ** decimals
    token_amount = Decimal(sell_raw) / divisor
    expected_sol = Decimal(quote.output_amount) / Decimal(1_000_000_000)
    minimum_raw = quote.route_payload.get("otherAmountThreshold")
    minimum_sol = (
        Decimal(str(minimum_raw)) / Decimal(1_000_000_000)
        if minimum_raw is not None else None
    )
    context.user_data["pending_sell_review"] = {
        "mint": str(mint), "sell_raw": sell_raw, "percentage": parts[1],
        "output_amount": quote.output_amount,
    }
    fee_bps = quote.route_payload.get("feeBps")
    review = (
        "🧾 *Sell quote review*\n"
        f"Sell: {parts[1]}% ({token_amount:,.{min(decimals, 8)}f} tokens)\n"
        f"Expected: {expected_sol:.6f} SOL\n"
        f"Minimum: {f'{minimum_sol:.6f} SOL' if minimum_sol is not None else 'Unknown'}\n"
        f"Price impact: {quote.price_impact_pct:.3f}%\n"
        f"Jupiter fee: {fee_bps if isinstance(fee_bps, int) else 'Unknown'} bps\n"
        "Network fees: Unknown\n\n"
        "This is a live quote preview only. No transaction has been created or signed."
    )
    if query.message:
        await query.message.reply_text(
            review,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("Confirm sell", callback_data="sell:confirm")],
                [InlineKeyboardButton("⬅️ Back", callback_data="nav:back"),
                 InlineKeyboardButton("🏠 Menu", callback_data="nav:home")],
            ]),
            parse_mode="Markdown",
        )


async def sell_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    pending = context.user_data.get("pending_sell_review")
    if not pending:
        if query.message:
            await query.message.reply_text("Sell quote expired. Refresh the token and request a new quote.")
        return
    user_id = str(query.from_user.id)
    repository: SqlWalletRepository | None = context.application.bot_data.get("wallet_repository")
    executor = context.application.bot_data.get("trade_executor")
    if repository is None or executor is None:
        if query.message:
            await query.message.reply_text(
                "Trading is not configured on this deployment. No transaction was created or sent.",
                reply_markup=_nav_keyboard(),
            )
        return
    try:
        wallet = await repository.get_for_user(user_id)
        if not wallet or wallet.status != "active" or not wallet.address:
            raise TradeRejected("No active GUARDX wallet was found.")
        request = TradeRequest(
            user_id=user_id,
            wallet_id=user_id,
            wallet_address=wallet.address,
            input_mint=str(pending["mint"]),
            output_mint=SOL_MINT,
            input_amount=int(pending["sell_raw"]),
            slippage_bps=100,
            action_key=uuid.uuid4().hex,
            side="sell",
            quoted_output_amount=int(pending["output_amount"]),
            user_confirmed=True,
        )
        result = await executor.execute(request)
        context.user_data.pop("pending_sell_review", None)
        if query.message:
            await query.message.reply_text(
                "✅ Sell confirmed on-chain.\n"
                f"Signature: `{result.signature}`\n"
                f"https://solscan.io/tx/{result.signature}",
                reply_markup=_nav_keyboard(),
            )
    except TradeRejected as exc:
        context.user_data.pop("pending_sell_review", None)
        if query.message:
            await query.message.reply_text(
                f"⛔ Sell not executed: {exc}\nYour tokens were not sold.",
                reply_markup=_nav_keyboard(),
            )
    except Exception:
        logger.exception("Sell execution returned an uncertain result")
        context.user_data.pop("pending_sell_review", None)
        if query.message:
            await query.message.reply_text(
                "⚠️ Sell result is uncertain. Do not retry yet; GUARDX must reconcile the action "
                "against Jupiter and Solana before another order is allowed.",
                reply_markup=_nav_keyboard(),
            )
