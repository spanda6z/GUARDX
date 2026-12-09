"""Read-only Solana JSON-RPC adapter.

This adapter never signs or broadcasts transactions. It only reads balances and
signature status, keeping execution behind the separate trade boundary.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.providers.contracts import TransactionStatus


class SolanaRpcError(RuntimeError):
    pass


class SolanaRpcProvider:
    def __init__(
        self,
        rpc_url: str,
        *,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        if not rpc_url.startswith("https://") and not rpc_url.startswith("http://"):
            raise ValueError("rpc_url must be an absolute HTTP(S) URL")
        self._rpc_url = rpc_url
        self._client = http_client
        self._timeout = timeout_seconds
        self._request_id = 0

    async def _rpc(self, method: str, params: list[Any]) -> dict[str, Any]:
        self._request_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": params,
        }
        if self._client is not None:
            response = await self._client.post(self._rpc_url, json=payload)
        else:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(self._rpc_url, json=payload)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict):
            raise SolanaRpcError("RPC returned a non-object response")
        if body.get("error") is not None:
            raise SolanaRpcError(f"{method} RPC error: {body['error']}")
        result = body.get("result")
        if not isinstance(result, dict):
            raise SolanaRpcError(f"{method} RPC response is missing result")
        return result

    async def get_sol_balance_lamports(self, address: str) -> int:
        if not address:
            raise ValueError("address is required")
        result = await self._rpc("getBalance", [address, {"commitment": "confirmed"}])
        value = result.get("value")
        if not isinstance(value, int) or value < 0:
            raise SolanaRpcError("getBalance returned an invalid lamport balance")
        return value

    async def get_token_balance_raw(self, owner_address: str, token_mint: str) -> int:
        """Sum finalized raw SPL token balances for all accounts owned by a wallet."""
        if not owner_address or not token_mint:
            raise ValueError("owner_address and token_mint are required")
        result = await self._rpc(
            "getTokenAccountsByOwner",
            [
                owner_address,
                {"mint": token_mint},
                {"encoding": "jsonParsed", "commitment": "finalized"},
            ],
        )
        accounts = result.get("value")
        if not isinstance(accounts, list):
            raise SolanaRpcError("getTokenAccountsByOwner returned an invalid value")
        total = 0
        for account in accounts:
            try:
                amount = account["account"]["data"]["parsed"]["info"]["tokenAmount"]["amount"]
            except (KeyError, TypeError) as exc:
                raise SolanaRpcError("Token account response is missing parsed amount") from exc
            if not isinstance(amount, str) or not amount.isdigit():
                raise SolanaRpcError("Token account response contains an invalid raw amount")
            total += int(amount)
        return total

    async def get_transaction_status(self, signature: str) -> TransactionStatus:
        if not signature:
            raise ValueError("signature is required")
        result = await self._rpc(
            "getSignatureStatuses",
            [[signature], {"searchTransactionHistory": True}],
        )
        values = result.get("value")
        if not isinstance(values, list) or len(values) != 1:
            raise SolanaRpcError("getSignatureStatuses returned an invalid value")
        status = values[0]
        if status is None:
            return TransactionStatus(confirmed=False, failed=False)
        if not isinstance(status, dict):
            raise SolanaRpcError("getSignatureStatuses returned an invalid status")
        err = status.get("err")
        confirmation = status.get("confirmationStatus")
        slot = status.get("slot")
        if slot is not None and (not isinstance(slot, int) or slot < 0):
            raise SolanaRpcError("getSignatureStatuses returned an invalid slot")
        failed = err is not None
        # Finalized is required before we mark a trade as settled in our DB.
        finalized = confirmation == "finalized" and not failed
        return TransactionStatus(
            confirmed=finalized,
            failed=failed,
            slot=slot,
            error=str(err) if failed else None,
        )

    async def get_token_decimals(self, token_mint: str) -> int:
        if not token_mint:
            raise ValueError("token_mint is required")
        result = await self._rpc(
            "getTokenSupply", [token_mint, {"commitment": "confirmed"}]
        )
        value = result.get("value")
        decimals = value.get("decimals") if isinstance(value, dict) else None
        if not isinstance(decimals, int) or not 0 <= decimals <= 18:
            raise SolanaRpcError("getTokenSupply returned invalid token decimals")
        return decimals


    async def get_token_holdings(self, owner_address: str) -> list[tuple[str, int, int]]:
        """Return non-zero finalized SPL and Token-2022 balances as (mint, raw, decimals)."""
        if not owner_address:
            raise ValueError("owner_address is required")
        programs = (
            "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
            "TokenzQdBNbLqP5VEhdkAS6EPF5Y2sQyYqz8x3sQ",
        )
        totals: dict[str, tuple[int, int]] = {}
        for program_id in programs:
            result = await self._rpc(
                "getTokenAccountsByOwner",
                [
                    owner_address,
                    {"programId": program_id},
                    {"encoding": "jsonParsed", "commitment": "finalized"},
                ],
            )
            accounts = result.get("value")
            if not isinstance(accounts, list):
                raise SolanaRpcError("getTokenAccountsByOwner returned an invalid value")
            for account in accounts:
                try:
                    info = account["account"]["data"]["parsed"]["info"]
                    mint = info["mint"]
                    amount = info["tokenAmount"]["amount"]
                    decimals = info["tokenAmount"]["decimals"]
                except (KeyError, TypeError) as exc:
                    raise SolanaRpcError("Token account response is missing parsed fields") from exc
                if (
                    not isinstance(mint, str)
                    or not isinstance(amount, str)
                    or not amount.isdigit()
                    or not isinstance(decimals, int)
                    or not 0 <= decimals <= 18
                ):
                    raise SolanaRpcError("Token account response contains invalid parsed fields")
                previous_raw, previous_decimals = totals.get(mint, (0, decimals))
                if previous_decimals != decimals:
                    raise SolanaRpcError("Token mint returned inconsistent decimals")
                totals[mint] = (previous_raw + int(amount), decimals)
        return [
            (mint, raw, decimals)
            for mint, (raw, decimals) in totals.items()
            if raw > 0
        ]
