"""Read-only Jupiter Swap API v2 quote client.

This adapter intentionally does not build, sign, or submit transactions.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

import httpx

from app.providers.contracts import SwapQuote


class JupiterApiError(RuntimeError):
    """Jupiter returned an unusable response or an HTTP error."""


class JupiterV2QuoteClient:
    BASE_URL = "https://api.jup.ag/swap/v2"

    def __init__(
        self,
        api_key: str = "",
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def get_quote(
        self, input_mint: str, output_mint: str, amount: int, slippage_bps: int,
        taker_address: str | None = None,
    ) -> SwapQuote:
        if not input_mint or not output_mint or input_mint == output_mint:
            raise ValueError("Distinct input and output mints are required")
        if amount <= 0:
            raise ValueError("amount must be positive")
        if not 1 <= slippage_bps <= 10_000:
            raise ValueError("slippage_bps must be between 1 and 10000")

        headers = {"x-api-key": self._api_key} if self._api_key else {}
        response = await self._client.get(
            f"{self.BASE_URL}/order",
            params={
                "inputMint": input_mint,
                "outputMint": output_mint,
                "amount": str(amount),
                "slippageBps": str(slippage_bps),
                **({"taker": taker_address} if taker_address else {}),
            },
            headers=headers,
        )
        try:
            response.raise_for_status()
            payload = response.json()
            in_amount = int(payload["inAmount"])
            out_amount = int(payload["outAmount"])
            impact_fraction = Decimal(str(payload["priceImpactPct"]))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, InvalidOperation) as exc:
            raise JupiterApiError("Jupiter quote request failed or returned invalid data") from exc

        if in_amount != amount or out_amount <= 0 or not impact_fraction.is_finite():
            raise JupiterApiError("Jupiter quote did not match the requested input amount")
        if impact_fraction < 0:
            raise JupiterApiError("Jupiter returned a negative price impact")

        # Jupiter expresses priceImpactPct as a decimal fraction; GUARDX policy stores percent.
        impact_percent = impact_fraction * Decimal(100)
        return SwapQuote(
            input_mint=input_mint,
            output_mint=output_mint,
            input_amount=in_amount,
            output_amount=out_amount,
            price_impact_pct=impact_percent,
            route_payload=payload,
        )
