"""Small authenticated Kalshi REST client for discovery and RFQ observation.

There are intentionally no accept/confirm/order methods in this first milestone.
RFQ creation is an explicit opt-in CLI action; it is not an order or a fill.
"""
from __future__ import annotations

import base64
import os
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote

import requests


class KalshiAPIError(RuntimeError):
    pass


class KalshiClient:
    def __init__(
        self,
        api_key_id: str | None = None,
        private_key_path: str | None = None,
        demo: bool | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.api_key_id = api_key_id or os.getenv("KALSHI_API_KEY_ID", "")
        self.private_key_path = private_key_path or os.getenv("KALSHI_PRIVATE_KEY_PATH", "")
        self.demo = (
            os.getenv("KALSHI_DEMO", "true").lower() in {"1", "true", "yes"}
            if demo is None else demo
        )
        self.base_url = (
            "https://external-api.demo.kalshi.co/trade-api/v2"
            if self.demo else "https://external-api.kalshi.com/trade-api/v2"
        )
        self.timeout = timeout
        self.session = requests.Session()
        self._private_key = None

    @property
    def authenticated(self) -> bool:
        return bool(self.api_key_id and self.private_key_path)

    def _signature_headers(self, method: str, path: str) -> dict[str, str]:
        if not self.authenticated:
            raise RuntimeError(
                "Authenticated Kalshi action requires KALSHI_API_KEY_ID and "
                "KALSHI_PRIVATE_KEY_PATH."
            )
        if self._private_key is None:
            from cryptography.hazmat.primitives import serialization
            self._private_key = serialization.load_pem_private_key(
                Path(self.private_key_path).expanduser().read_bytes(), password=None
            )
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        timestamp = str(int(time.time() * 1000))
        signed_path = f"/trade-api/v2{path}"
        message = f"{timestamp}{method.upper()}{signed_path}".encode("utf-8")
        signature = self._private_key.sign(
            message,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=hashes.SHA256().digest_size,
            ),
            hashes.SHA256(),
        )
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
        """Discover BTC/ETH 15-minute markets using Kalshi's series filter.

        Series tickers are explicit defaults verified against the current
        Kalshi catalog. Override them if Kalshi changes its product series.
        """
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
        payload: dict[str, Any] = {
            "market_ticker": market_ticker,
            "rest_remainder": False,
            "obscure_creator_id": True,
        }
        # Kalshi requires exactly one sizing mode: contract count OR target cost.
        if target_cost_dollars is not None:
            payload["target_cost_dollars"] = target_cost_dollars
        else:
            payload["contracts_fp"] = contracts
        return self.request("POST", "/communications/rfqs", payload=payload, auth=True)

    def list_quotes(self, rfq_id: str, limit: int = 100) -> dict[str, Any]:
        # Kalshi requires an ownership filter. rfq_user_filter=self returns
        # quotes on RFQs created by this authenticated account.
        return self.request(
            "GET",
            "/communications/quotes",
            params={"rfq_id": rfq_id, "rfq_user_filter": "self", "limit": min(limit, 500)},
            auth=True,
        )
