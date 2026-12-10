"""Small authenticated Kalshi REST client for discovery and RFQ observation.

RFQ creation is an explicit, Demo-only research action behind
KALSHI_RFQ_ENABLED=true. There are intentionally no quote-acceptance,
quote-confirmation, or order-submission methods in this package.
"""
from __future__ import annotations

import base64
import os
import re
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote

import requests
from dotenv import load_dotenv

# Match Pairlock's local environment convention while retaining .env support.
load_dotenv('.env.local', override=False)
load_dotenv('.env', override=False)


class KalshiAPIError(RuntimeError):
    pass


class KalshiClient:
    def __init__(
        self,
        api_key_id: str | None = None,
        private_key_path: str | None = None,
        demo: bool | None = None,
        timeout: float = 15.0,
        private_key_pem: str | None = None,
    ) -> None:
        # Canonical names are shared with Pairlock. Legacy names remain
        # supported so existing local .env files do not break.
        self.api_key_id = (
            api_key_id
            or os.getenv("KALSHI_KEY_ID")
            or os.getenv("KALSHI_API_KEY_ID", "")
        )
        self.private_key_path = (
            private_key_path or os.getenv("KALSHI_PRIVATE_KEY_PATH", "")
        )
        self.private_key_pem = (
            private_key_pem or os.getenv("KALSHI_PRIVATE_KEY_PEM", "")
        )

        if demo is None:
            configured_env = os.getenv("KALSHI_ENV", "").strip().lower()
            if configured_env:
                if configured_env not in {"demo", "production"}:
                    raise ValueError("KALSHI_ENV must be either 'demo' or 'production'.")
                demo = configured_env == "demo"
            else:
                demo = os.getenv("KALSHI_DEMO", "true").lower() in {
                    "1", "true", "yes"
                }

        self.demo = demo
        self.base_url = (
            "https://external-api.demo.kalshi.co/trade-api/v2"
            if self.demo else "https://external-api.kalshi.com/trade-api/v2"
        )
        self.timeout = timeout
        self.session = requests.Session()
        self._private_key = None

    @property
    def authenticated(self) -> bool:
        return bool(self.api_key_id and (self.private_key_pem or self.private_key_path))

    def _load_private_key(self):
        if self._private_key is not None:
            return self._private_key

        from cryptography.hazmat.primitives import serialization

        if self.private_key_pem:
            pem = self.private_key_pem.replace("\\n", "\n").encode("utf-8")
        elif self.private_key_path:
            pem = Path(self.private_key_path).expanduser().read_bytes()
        else:
            raise RuntimeError(
                "Authenticated Kalshi action requires KALSHI_KEY_ID and "
                "KALSHI_PRIVATE_KEY_PEM or KALSHI_PRIVATE_KEY_PATH."
            )

        self._private_key = serialization.load_pem_private_key(
            pem,
            password=None,
        )
        return self._private_key

    def _signature_headers(self, method: str, path: str) -> dict[str, str]:
        if not self.authenticated:
            raise RuntimeError(
                "Authenticated Kalshi action requires KALSHI_KEY_ID and "
                "KALSHI_PRIVATE_KEY_PEM or KALSHI_PRIVATE_KEY_PATH."
            )

        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

        timestamp = str(int(time.time() * 1000))
        normalized_path = path.split("?", 1)[0]
        signed_path = f"/trade-api/v2{normalized_path}"
        message = f"{timestamp}{method.upper()}{signed_path}".encode("utf-8")
        private_key = self._load_private_key()

        if isinstance(private_key, Ed25519PrivateKey):
            signature = private_key.sign(message)
        elif isinstance(private_key, RSAPrivateKey):
            signature = private_key.sign(
                message,
                padding.PSS(
                    mgf=padding.MGF1(hashes.SHA256()),
                    salt_length=hashes.SHA256().digest_size,
                ),
                hashes.SHA256(),
            )
        else:
            raise TypeError("Kalshi API key must be an RSA or Ed25519 private key.")

        return {
            "KALSHI-ACCESS-KEY": self.api_key_id,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode("ascii"),
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
            "Content-Type": "application/json",
        }

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        payload: Mapping[str, Any] | None = None,
        auth: bool = False,
    ) -> dict[str, Any]:
        normalized_path = path if path.startswith("/") else f"/{path}"
        headers = self._signature_headers(method, normalized_path) if auth else {}
        response = self.session.request(
            method.upper(),
            self.base_url + normalized_path,
            params=params,
            json=payload,
            headers=headers,
            timeout=self.timeout,
        )
        if not response.ok:
            try:
                detail = response.json()
            except ValueError:
                detail = response.text[:1000]
            raise KalshiAPIError(f"Kalshi HTTP {response.status_code}: {detail}")
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def list_markets(
        self,
        *,
        status: str = "open",
        limit: int = 200,
        cursor: str | None = None,
        series_ticker: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"status": status, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        if series_ticker:
            params["series_ticker"] = series_ticker
        return self.request("GET", "/markets", params=params)

    def discover_crypto_15m_markets(
        self,
        series_tickers: tuple[str, ...] = ("KXBTC15M", "KXETH15M"),
        max_pages_per_series: int = 3,
    ) -> list[dict[str, Any]]:
        """Discover BTC/ETH 15-minute markets using Kalshi's series filter."""
        matches: list[dict[str, Any]] = []
        seen: set[str] = set()
        for series_ticker in series_tickers:
            cursor = None
            for _ in range(max_pages_per_series):
                page = self.list_markets(cursor=cursor, series_ticker=series_ticker)
                for market in page.get("markets", []):
                    ticker = str(market.get("ticker", ""))
                    if ticker and ticker not in seen:
                        seen.add(ticker)
                        matches.append(market)
                cursor = page.get("cursor")
                if not cursor:
                    break
        return matches

    def create_combo_market(
        self, collection_ticker: str, selected_markets: list[dict[str, str]]
    ) -> dict[str, Any]:
        if os.getenv("KALSHI_COMBO_MARKET_CREATION_ENABLED", "").lower() != "true":
            raise RuntimeError("Combo-market creation is disabled. Set KALSHI_COMBO_MARKET_CREATION_ENABLED=true to explicitly enable Demo creation.")
        if not self.demo:
            raise RuntimeError("Combo-market creation is restricted to Kalshi Demo.")
        if not self.authenticated:
            raise RuntimeError("Authenticated Kalshi Demo credentials are required.")
        if len(selected_markets) not in (2, 3):
            raise ValueError("combo market creation supports 2-3 selected markets")
        payload = {
            "selected_markets": selected_markets,
            "with_market_payload": True,
        }
        return self.request(
            "POST",
            f"/multivariate_event_collections/{quote(collection_ticker, safe='')}",
            payload=payload,
            auth=True,
        )

    def create_rfq(
        self,
        market_ticker: str,
        contracts: str = "1.00",
        *,
        target_cost_dollars: str | None = None,
    ) -> dict[str, Any]:
        if os.getenv("KALSHI_RFQ_ENABLED", "").lower() != "true":
            raise RuntimeError("RFQ creation is disabled. Set KALSHI_RFQ_ENABLED=true to explicitly enable Demo RFQs.")
        if not self.demo:
            raise RuntimeError("RFQ creation is restricted to Kalshi Demo.")
        if not self.authenticated:
            raise RuntimeError("Authenticated Kalshi Demo credentials are required.")

        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{1,159}", market_ticker):
            raise ValueError("market_ticker must be a valid Kalshi ticker")

        payload: dict[str, Any] = {
            "market_ticker": market_ticker,
            "rest_remainder": False,
            "obscure_creator_id": True,
        }
        # Kalshi requires exactly one sizing mode: contract count OR target cost.
        if target_cost_dollars is not None:
            target = target_cost_dollars.strip()
            if not re.fullmatch(r"\d+(?:\.\d{1,6})?", target):
                raise ValueError("target_cost_dollars must be a positive decimal with up to six places")
            try:
                if Decimal(target) <= 0:
                    raise ValueError("target_cost_dollars must be positive")
            except InvalidOperation as exc:
                raise ValueError("target_cost_dollars must be a valid decimal") from exc
            payload["target_cost_dollars"] = target
        else:
            count = contracts.strip()
            if not re.fullmatch(r"\d+(?:\.\d{1,2})?", count):
                raise ValueError("contracts must be a positive decimal with at most two places")
            try:
                if Decimal(count) <= 0:
                    raise ValueError("contracts must be positive")
            except InvalidOperation as exc:
                raise ValueError("contracts must be a valid decimal") from exc
            payload["contracts_fp"] = count
        return self.request("POST", "/communications/rfqs", payload=payload, auth=True)

    def list_quotes(self, rfq_id: str, limit: int = 100) -> dict[str, Any]:
        if not self.authenticated:
            raise RuntimeError("Authenticated Kalshi credentials are required.")
        return self.request(
            "GET",
            "/communications/quotes",
            params={
                "rfq_id": rfq_id,
                "rfq_user_filter": "self",
                "limit": min(max(int(limit), 1), 500),
            },
            auth=True,
        )
