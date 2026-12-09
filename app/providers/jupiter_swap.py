"""Jupiter Swap API v2 order/sign/execute adapter.

Transaction signing is delegated to an injected wallet authority. This module
never receives private keys and never broadcasts an unsigned transaction.
"""
from __future__ import annotations

import base64
import binascii
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.providers.contracts import (
    SubmittedTransaction,
    SwapQuote,
    WalletTransactionSigner,
)


class JupiterApiError(RuntimeError):
    """Jupiter returned an unusable response or an execution failure."""


class JupiterV2SwapProvider:
    BASE_URL = "https://api.jup.ag/swap/v2"

    def __init__(
        self,
        signer: WalletTransactionSigner,
        api_key: str = "",
        *,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._signer = signer
        self._api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["x-api-key"] = self._api_key
        return headers

    async def get_quote(
        self,
        input_mint: str,
        output_mint: str,
        amount: int,
        slippage_bps: int,
        taker_address: str,
    ) -> SwapQuote:
        if not input_mint or not output_mint or input_mint == output_mint:
            raise ValueError("Distinct input and output mints are required")
        if amount <= 0:
            raise ValueError("amount must be positive")
        if not 1 <= slippage_bps <= 10_000:
            raise ValueError("slippage_bps must be between 1 and 10000")
        if not taker_address:
            raise ValueError("taker_address is required to build a signable Jupiter order")

        response = await self._client.get(
            f"{self.BASE_URL}/order",
            params={
                "inputMint": input_mint,
                "outputMint": output_mint,
                "amount": str(amount),
                "slippageBps": str(slippage_bps),
                "taker": taker_address,
            },
            headers=self._headers(),
        )
        try:
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise TypeError("order response must be an object")
            in_amount = int(payload["inAmount"])
            out_amount = int(payload["outAmount"])
            impact_fraction = Decimal(str(payload["priceImpactPct"]))
            transaction = payload["transaction"]
            request_id = payload["requestId"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError, InvalidOperation) as exc:
            raise JupiterApiError("Jupiter order request failed or returned invalid data") from exc

        if in_amount != amount or out_amount <= 0:
            raise JupiterApiError("Jupiter order does not match the requested input amount")
        if not impact_fraction.is_finite() or impact_fraction < 0:
            raise JupiterApiError("Jupiter returned an invalid price impact")
        self._validate_base64(transaction, "unsigned transaction")
        if not isinstance(request_id, str) or not request_id:
            raise JupiterApiError("Jupiter order is missing requestId")

        return SwapQuote(
            input_mint=input_mint,
            output_mint=output_mint,
            input_amount=in_amount,
            output_amount=out_amount,
            price_impact_pct=impact_fraction * Decimal(100),
            route_payload=payload,
        )

    async def submit_swap(self, wallet_id: str, quote: SwapQuote) -> SubmittedTransaction:
        if not wallet_id:
            raise ValueError("wallet_id is required")
        transaction = quote.route_payload.get("transaction")
        request_id = quote.route_payload.get("requestId")
        self._validate_base64(transaction, "unsigned transaction")
        if not isinstance(request_id, str) or not request_id:
            raise JupiterApiError("Jupiter order is missing requestId")

        signed_transaction = await self._signer.sign_transaction(wallet_id, transaction)
        self._validate_base64(signed_transaction, "signed transaction")
        response = await self._client.post(
            f"{self.BASE_URL}/execute",
            headers=self._headers(),
            json={"signedTransaction": signed_transaction, "requestId": request_id},
        )
        try:
            response.raise_for_status()
            result: Any = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise JupiterApiError("Jupiter execute request failed") from exc

        if not isinstance(result, dict):
            raise JupiterApiError("Jupiter execute response must be an object")
        status = result.get("status")
        signature = result.get("signature")
        if status == "Failed" and isinstance(signature, str) and signature:
            # Preserve the signature so the caller can verify the on-chain failure.
            return SubmittedTransaction(signature=signature)
        if status != "Success":
            detail = result.get("error") or result.get("code") or "unknown execution failure"
            raise JupiterApiError(f"Jupiter reported swap failure: {detail}")
        if not isinstance(signature, str) or not signature:
            raise JupiterApiError("Jupiter reported success without a transaction signature")
        return SubmittedTransaction(signature=signature)

    @staticmethod
    def _validate_base64(value: object, label: str) -> None:
        if not isinstance(value, str) or not value:
            raise JupiterApiError(f"Jupiter order is missing {label}")
        try:
            decoded = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise JupiterApiError(f"Jupiter returned an invalid {label}") from exc
        if not decoded:
            raise JupiterApiError(f"Jupiter returned an empty {label}")
