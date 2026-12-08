import httpx
import pytest

from app.providers.privy import PrivyWalletProvider


@pytest.mark.asyncio
async def test_create_wallet_looks_up_before_creating_and_parses_response() -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json={"data": {"wallets": []}})
        assert request.headers["privy-app-id"] == "app"
        assert request.headers["authorization"].startswith("Basic ")
        body = __import__("json").loads(request.content)
        assert body["chain_type"] == "solana"
        assert body["owner_id"] == "owner-key-id"
        return httpx.Response(
            201,
            json={"data": {"id": "wallet-id", "address": "So11111111111111111111111111111111111111112"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = PrivyWalletProvider("app", "secret", "owner-key-id", client=client)
        wallet = await provider.create_wallet("telegram-user-42")
    assert calls == ["GET", "POST"]
    assert wallet.provider_wallet_id == "wallet-id"
    assert wallet.address.startswith("So")


@pytest.mark.asyncio
async def test_existing_wallet_is_reused_without_post() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(
            200,
            json={"data": {"wallets": [{"id": "existing", "address": "So11111111111111111111111111111111111111112"}]}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = PrivyWalletProvider("app", "secret", "owner", client=client)
        wallet = await provider.create_wallet("telegram-user-42")
    assert wallet.provider_wallet_id == "existing"


def test_privy_provider_requires_explicit_owner() -> None:
    with pytest.raises(ValueError, match="PRIVY_OWNER_ID"):
        PrivyWalletProvider("app", "secret", "")
