import httpx
import pytest

from app.providers.solana_rpc import SolanaRpcError, SolanaRpcProvider


@pytest.mark.asyncio
async def test_get_sol_balance_lamports() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = __import__("json").loads(request.content)
        assert body["method"] == "getBalance"
        assert body["params"][1]["commitment"] == "confirmed"
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"context": {"slot": 1}, "value": 12345}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        assert await rpc.get_sol_balance_lamports("11111111111111111111111111111111") == 12345


@pytest.mark.asyncio
async def test_signature_status_requires_finalized() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = __import__("json").loads(request.content)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"value": [{"slot": 42, "err": None, "confirmationStatus": "confirmed"}]}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        status = await rpc.get_transaction_status("sig")
        assert status.confirmed is False
        assert status.failed is False
        assert status.slot == 42


@pytest.mark.asyncio
async def test_signature_status_reports_on_chain_failure() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = __import__("json").loads(request.content)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"value": [{"slot": 43, "err": {"InstructionError": [0, "Custom"]}, "confirmationStatus": "finalized"}]}})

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
        body = __import__("json").loads(request.content)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32000, "message": "unavailable"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rpc = SolanaRpcProvider("https://rpc.example", http_client=client)
        with pytest.raises(SolanaRpcError):
            await rpc.get_sol_balance_lamports("11111111111111111111111111111111")
