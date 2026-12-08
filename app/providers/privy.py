"""Privy server-wallet adapter.

Wallet creation is enabled only when an explicit Privy owner ID is configured.
This prevents GUARDX from silently creating wallets with an unintended owner.
"""
from __future__ import annotations

import hashlib
from typing import Any

import httpx

from app.providers.contracts import Wallet


class PrivyApiError(RuntimeError):
    """Privy rejected a request or returned an invalid response."""


class PrivyWalletProvider:
    BASE_URL = "https://api.privy.io/v1"

    def __init__(
        self,
        app_id: str,
        app_secret: str,
        owner_id: str,
        *,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        if not app_id or not app_secret:
            raise ValueError("Privy app credentials are required")
        if not owner_id:
            raise ValueError("PRIVY_OWNER_ID must identify the configured wallet owner")
        self._app_id = app_id
        self._app_secret = app_secret
        self._owner_id = owner_id
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        return {"privy-app-id": self._app_id, "Content-Type": "application/json"}

    @staticmethod
    def _external_id(user_id: str) -> str:
        digest = hashlib.sha256(user_id.encode("utf-8")).hexdigest()
        return f"guardx-{digest[:48]}"

    async def create_wallet(self, user_id: str) -> Wallet:
        if not user_id or len(user_id) > 128:
            raise ValueError("user_id must contain 1–128 characters")
        external_id = self._external_id(user_id)
        auth = (self._app_id, self._app_secret)

        # First recover a wallet from a previous attempt. This is important if
        # the provider created it but the caller lost the response.
        existing = await self._get_by_external_id(external_id, auth)
        if existing is not None:
            return existing

        response = await self._client.post(
            f"{self.BASE_URL}/wallets",
            auth=auth,
            headers=self._headers(),
            json={
                "chain_type": "solana",
                "owner_id": self._owner_id,
                "external_id": external_id,
                "display_name": "GUARDX user wallet",
            },
        )
        try:
            response.raise_for_status()
            payload = response.json()
            wallet_data = payload.get("data", payload)
            wallet = self._parse_wallet(wallet_data)
            if wallet is None:
                raise PrivyApiError("Privy create response did not contain wallet identity")
            return wallet
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            # Never blindly issue a second create after an ambiguous result.
            recovered = await self._get_by_external_id(external_id, auth)
            if recovered is not None:
                return recovered
            raise PrivyApiError(
                "Privy wallet creation failed; verify provider state before retrying"
            ) from exc

    async def _get_by_external_id(
        self, external_id: str, auth: tuple[str, str]
    ) -> Wallet | None:
        response = await self._client.get(
            f"{self.BASE_URL}/wallets",
            params={"external_id": external_id},
            auth=auth,
            headers=self._headers(),
        )
        try:
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise PrivyApiError("Privy wallet lookup failed") from exc

        data: Any = payload.get("data", payload)
        if isinstance(data, dict) and "wallets" in data:
            data = data["wallets"]
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise PrivyApiError("Privy wallet lookup returned an invalid response")
        for item in data:
            if isinstance(item, dict):
                parsed = self._parse_wallet(item)
                if parsed is not None:
                    return parsed
        return None

    @staticmethod
    def _parse_wallet(data: dict[str, Any]) -> Wallet | None:
        address = data.get("address") or data.get("public_key")
        wallet_id = data.get("id")
        if not isinstance(address, str) or not isinstance(wallet_id, str):
            return None
        return Wallet(address=address, provider_wallet_id=wallet_id)

    async def get_sol_balance_lamports(self, address: str) -> int:
        raise NotImplementedError(
            "Use SolanaRpcProvider for chain balances; Privy is only the wallet authority"
        )
