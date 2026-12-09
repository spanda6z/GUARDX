import base64

import httpx
import pytest

from app.providers.jupiter_swap import (
    JupiterApiError,
    JupiterV2SwapProvider,
)

UNSIGNED = base64.b64encode(b"unsigned-versioned-transaction").decode()
SIGNED = base64.b64encode(b"signed-versioned-transaction").decode()


class FakeSigner:
    def __init__(self):
        self.calls = []

    async def sign_transaction(self, wallet_id, transaction_base64):
        self.calls.append((wallet_id, transaction_base64))
        return SIGNED


@pytest.mark.asyncio
async def test_order_is_signed_and_executed_with_same_request_id():
    calls = []
    signer = FakeSigner()

    async def handler(request):
        calls.append(request)
        if request.method == "GET":
            assert request.url.params["taker"] == "WalletPubKey"
            return httpx.Response(
                200,
                json={
                    "inAmount": "1000",
                    "outAmount": "900",
                    "priceImpactPct": "0.01",
                    "transaction": UNSIGNED,
                    "requestId": "order-123",
                },
            )
        assert request.url.path == "/swap/v2/execute"
        assert request.read()
        return httpx.Response(200, json={"status": "Success", "signature": "sig-123"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = JupiterV2SwapProvider(signer, client=client)
    quote = await provider.get_quote("mint-in", "mint-out", 1000, 50, "WalletPubKey")
    submitted = await provider.submit_swap("privy-wallet-id", quote)

    assert len(calls) == 2
    assert signer.calls == [("privy-wallet-id", UNSIGNED)]
    assert submitted.signature == "sig-123"
    await provider.close()
    await client.aclose()


@pytest.mark.asyncio
async def test_execute_failure_is_not_reported_as_a_submitted_swap():
    signer = FakeSigner()

    async def handler(request):
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "inAmount": "1000",
                    "outAmount": "900",
                    "priceImpactPct": "0.01",
                    "transaction": UNSIGNED,
                    "requestId": "order-123",
                },
            )
        return httpx.Response(200, json={"status": "Failed", "error": "slippage exceeded"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = JupiterV2SwapProvider(signer, client=client)
    quote = await provider.get_quote("mint-in", "mint-out", 1000, 50, "WalletPubKey")
    with pytest.raises(JupiterApiError, match="slippage exceeded"):
        await provider.submit_swap("privy-wallet-id", quote)
    await provider.close()
    await client.aclose()


def test_quote_rejects_empty_or_invalid_transaction():
    with pytest.raises(JupiterApiError, match="missing unsigned transaction"):
        JupiterV2SwapProvider._validate_base64(None, "unsigned transaction")
    with pytest.raises(JupiterApiError, match="invalid unsigned transaction"):
        JupiterV2SwapProvider._validate_base64("not base64!", "unsigned transaction")


@pytest.mark.asyncio
async def test_failed_execute_with_signature_returns_signature_for_chain_reconciliation():
    signer = FakeSigner()

    async def handler(request):
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "inAmount": "1000",
                    "outAmount": "900",
                    "priceImpactPct": "0.01",
                    "transaction": UNSIGNED,
                    "requestId": "order-123",
                },
            )
        return httpx.Response(
            200, json={"status": "Failed", "signature": "failed-signature", "error": "slippage"}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = JupiterV2SwapProvider(signer, client=client)
    quote = await provider.get_quote("mint-in", "mint-out", 1000, 50, "WalletPubKey")
    submitted = await provider.submit_swap("wallet-id", quote)
    assert submitted.signature == "failed-signature"
    await provider.close()
    await client.aclose()
