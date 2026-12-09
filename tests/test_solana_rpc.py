import json

import httpx
import pytest

from app.providers.solana_rpc import SolanaRpcError, SolanaRpcProvider


@pytest.mark.asyncio
async def test_get_sol_balance_lamports() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["method"] == "getBalance"
        assert body["params"][1]["commitment"] == "confirmed"
        result = {"context": {"slot": 1}, "value": 12345}
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "result": result},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        address = "11111111111111111111111111111111"
        assert await rpc.get_sol_balance_lamports(address) == 12345


@pytest.mark.asyncio
async def test_signature_status_requires_finalized() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        value = [{"slot": 42, "err": None, "confirmationStatus": "confirmed"}]
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "result": {"value": value}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        status = await rpc.get_transaction_status("sig")
        assert status.confirmed is False
        assert status.failed is False
        assert status.slot == 42


@pytest.mark.asyncio
async def test_signature_status_reports_on_chain_failure() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        value = [
            {
                "slot": 43,
                "err": {"InstructionError": [0, "Custom"]},
                "confirmationStatus": "finalized",
            }
        ]
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "result": {"value": value}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        status = await rpc.get_transaction_status("sig")
        assert status.confirmed is False
        assert status.failed is True
        assert status.slot == 43
        assert status.error is not None


@pytest.mark.asyncio
async def test_rpc_error_is_not_treated_as_zero_balance() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        error = {"code": -32000, "message": "unavailable"}
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "error": error},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        address = "11111111111111111111111111111111"
        with pytest.raises(SolanaRpcError):
            await rpc.get_sol_balance_lamports(address)


@pytest.mark.asyncio
async def test_get_finalized_token_balance_sums_all_owned_accounts() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["method"] == "getTokenAccountsByOwner"
        assert body["params"][1] == {"mint": "TokenMint"}
        assert body["params"][2]["commitment"] == "finalized"
        value = [
            {"account": {"data": {"parsed": {"info": {"tokenAmount": {"amount": "125"}}}}}},
            {"account": {"data": {"parsed": {"info": {"tokenAmount": {"amount": "375"}}}}}},
        ]
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "result": {"value": value}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        assert await rpc.get_token_balance_raw("Owner", "TokenMint") == 500


@pytest.mark.asyncio
async def test_token_balance_rejects_malformed_raw_amount() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        value = [
            {"account": {"data": {"parsed": {"info": {"tokenAmount": {"amount": "1.5"}}}}}},
        ]
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "result": {"value": value}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        with pytest.raises(SolanaRpcError):
            await rpc.get_token_balance_raw("Owner", "TokenMint")


@pytest.mark.asyncio
async def test_get_token_decimals_reads_mint_supply() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["method"] == "getTokenSupply"
        assert body["params"][0] == "TokenMint"
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"value": {"amount": "123456", "decimals": 6}},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        assert await rpc.get_token_decimals("TokenMint") == 6


@pytest.mark.asyncio
async def test_get_token_holdings_reads_spl_and_token_2022_accounts():
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        body = json.loads(request.content)
        assert body["method"] == "getTokenAccountsByOwner"
        calls += 1
        if calls == 1:
            mint, amount, decimals = "MintOne", "2500", 2
        else:
            mint, amount, decimals = "MintTwo", "900", 3
        account = {
            "account": {
                "data": {
                    "parsed": {
                        "info": {
                            "mint": mint,
                            "tokenAmount": {
                                "amount": amount,
                                "decimals": decimals,
                            },
                        }
                    }
                }
            }
        }
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "result": {"value": [account]}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        holdings = await rpc.get_token_holdings("Owner")
    assert calls == 2
    assert set(holdings) == {("MintOne", 2500, 2), ("MintTwo", 900, 3)}
