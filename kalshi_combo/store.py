"""SQLite journal for RFQs, quotes, model evaluations, and settlement outcomes."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping


class ComboStore:
    def __init__(self, path: str | Path = "data/kalshi_combos.sqlite3") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS rfqs (
                    rfq_id TEXT PRIMARY KEY,
                    market_ticker TEXT NOT NULL,
                    contracts_fp TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    raw_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS quotes (
                    quote_id TEXT PRIMARY KEY,
                    rfq_id TEXT NOT NULL,
                    market_ticker TEXT,
                    yes_bid_dollars TEXT,
                    no_bid_dollars TEXT,
                    status TEXT,
                    observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    raw_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_quotes_rfq ON quotes(rfq_id);
                CREATE TABLE IF NOT EXISTS evaluations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rfq_id TEXT,
                    market_ticker TEXT,
                    combo_ask REAL NOT NULL,
                    decision_json TEXT NOT NULL,
                    legs_json TEXT NOT NULL,
                    correlation_json TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS outcomes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rfq_id TEXT,
                    market_ticker TEXT NOT NULL,
                    result TEXT NOT NULL,
                    observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    notes TEXT
                );
            """)

    def record_rfq(self, payload: Mapping[str, Any]) -> None:
        rfq_id = payload.get("id") or payload.get("rfq_id")
        if not rfq_id:
            raise ValueError("RFQ response did not contain an id")
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO rfqs(rfq_id, market_ticker, contracts_fp, raw_json) VALUES(?,?,?,?)",
                (rfq_id, payload.get("market_ticker", ""), payload.get("contracts_fp"), json.dumps(payload)),
            )

    def record_quotes(self, rfq_id: str, payload: Mapping[str, Any]) -> int:
        quotes = payload.get("quotes", [])
        with self._connect() as conn:
            for quote in quotes:
                quote_id = quote.get("id") or quote.get("quote_id")
                if not quote_id:
                    continue
                conn.execute(
                    """INSERT OR REPLACE INTO quotes
                    (quote_id, rfq_id, market_ticker, yes_bid_dollars, no_bid_dollars, status, raw_json)
                    VALUES(?,?,?,?,?,?,?)""",
                    (
                        quote_id, rfq_id, quote.get("market_ticker"),
                        quote.get("yes_bid_dollars", quote.get("yes_bid")),
                        quote.get("no_bid_dollars", quote.get("no_bid")),
                        quote.get("status"), json.dumps(quote),
                    ),
                )
        return len(quotes)

    def record_evaluation(
        self, combo_ask: float, decision: Mapping[str, Any],
        legs: list[Mapping[str, Any]], correlation: Any = None,
        rfq_id: str | None = None, market_ticker: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO evaluations
                (rfq_id, market_ticker, combo_ask, decision_json, legs_json, correlation_json)
                VALUES(?,?,?,?,?,?)""",
                (
                    rfq_id, market_ticker, combo_ask, json.dumps(decision),
                    json.dumps(legs), json.dumps(correlation),
                ),
            )

    def record_outcome(
        self, market_ticker: str, result: str,
        rfq_id: str | None = None, notes: str | None = None,
    ) -> None:
        normalized = result.lower()
        if normalized not in {"yes", "no", "void", "unknown"}:
            raise ValueError("result must be yes, no, void, or unknown")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO outcomes(rfq_id, market_ticker, result, notes) VALUES(?,?,?,?)",
                (rfq_id, market_ticker, normalized, notes),
            )

    def counts(self) -> dict[str, int]:
        with self._connect() as conn:
            return {
                table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in ("rfqs", "quotes", "evaluations", "outcomes")
            }
