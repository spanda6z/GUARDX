from decimal import Decimal

import httpx
import pytest

from app.providers.jupiter import JupiterApiError, JupiterV2QuoteClient


@pytest.mark.asyncio
async def test_jupiter_v2_quote_parses_amounts_and_percent_impact():
    def handler(request):
        assert request.url.path == "/swap/v2/order"
        assert request.url.params["amount"] == "1000000"
        assert request.url.params["slippageBps"] == "75"
        return httpx.Response(
            200,
            json={
                "inAmount": "1000000",
                "outAmount": "245000",
                "priceImpactPct": "0.0125",
                "routePlan": [],
                "transaction": None,
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = JupiterV2QuoteClient(client=client)
    quote = await adapter.get_quote("mint-in", "mint-out", 1_000_000, 75)

    assert quote.input_amount == 1_000_000
    assert quote.output_amount == 245_000
    assert quote.price_impact_pct == Decimal("1.2500")
    await adapter.close()
    await client.aclose()


@pytest.mark.asyncio
async def test_jupiter_v2_rejects_mismatched_input_amount():
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"inAmount": "999", "outAmount": "10", "priceImpactPct": "0.01"},
            )
        )
    )
    adapter = JupiterV2QuoteClient(client=client)
    with pytest.raises(JupiterApiError):
        await adapter.get_quote("mint-in", "mint-out", 1000, 50)
    await client.aclose()


@pytest.mark.asyncio
async def test_jupiter_v2_rejects_http_error():
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(429, json={"error": "rate"}))
    )
    adapter = JupiterV2QuoteClient(client=client)
    with pytest.raises(JupiterApiError):
        await adapter.get_quote("mint-in", "mint-out", 1000, 50)
    await client.aclose()
