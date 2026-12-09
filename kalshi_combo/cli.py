"""Command line entry points for the Kalshi combo research workflow."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .client import KalshiClient
from .probability import combo_decision
from .store import ComboStore


def _client() -> KalshiClient:
    return KalshiClient()


def main() -> None:
    parser = argparse.ArgumentParser(description="Kalshi combo edge research engine")
    parser.add_argument("--db", default="data/kalshi_combos.sqlite3")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("discover", help="List open crypto 15-minute market candidates")

    create = sub.add_parser("create-combo", help="Create a multivariate combo market (no order)")
    create.add_argument("--collection", required=True)
    create.add_argument("--markets-json", required=True, help="JSON file containing selected_markets")

    rfq = sub.add_parser("request-rfq", help="Request quotes for an existing combo market")
    rfq.add_argument("--market-ticker", required=True)
    rfq.add_argument("--contracts", default="1.00")
    rfq.add_argument("--target-cost", default=None)

    quotes = sub.add_parser("collect-quotes", help="Fetch quotes on an RFQ created by this account")
    quotes.add_argument("--rfq-id", required=True)

    evaluate = sub.add_parser("evaluate", help="Evaluate a quote using correlated terminal-price simulation")
    evaluate.add_argument("--legs-json", required=True)
    evaluate.add_argument("--correlation-json", default=None)
    evaluate.add_argument("--ask", required=True, type=float)
    evaluate.add_argument("--min-edge", default=0.02, type=float)
    evaluate.add_argument("--simulations", default=100000, type=int)
    evaluate.add_argument("--rfq-id", default=None)
    evaluate.add_argument("--market-ticker", default=None)

    args = parser.parse_args()
    store = ComboStore(args.db)

    if args.command == "discover":
        markets = _client().discover_crypto_15m_markets()
        print(json.dumps(markets, indent=2))
        print(f"\nFound {len(markets)} candidate markets.")
        return

    if args.command == "create-combo":
        selected = json.loads(Path(args.markets_json).read_text(encoding="utf-8"))
        if isinstance(selected, dict):
            selected = selected.get("selected_markets", [])
        response = _client().create_combo_market(args.collection, selected)
        print(json.dumps(response, indent=2))
        return

    if args.command == "request-rfq":
        response = _client().create_rfq(
            args.market_ticker, args.contracts, target_cost_dollars=args.target_cost
        )
        store.record_rfq(response)
        response.setdefault("market_ticker", args.market_ticker)
        response.setdefault("contracts_fp", args.contracts if args.target_cost is None else None)
        print(json.dumps(response, indent=2))
        print("RFQ created. No quote was accepted and no order was placed.")
        return

    if args.command == "collect-quotes":
        response = _client().list_quotes(args.rfq_id)
        count = store.record_quotes(args.rfq_id, response)
        print(json.dumps(response, indent=2))
        print(f"Stored {count} quote rows.")
        return

    if args.command == "evaluate":
        legs = json.loads(Path(args.legs_json).read_text(encoding="utf-8"))
        corr = json.loads(Path(args.correlation_json).read_text(encoding="utf-8")) if args.correlation_json else None
        decision = combo_decision(
            legs, corr, args.ask, min_edge=args.min_edge, simulations=args.simulations
        )
        store.record_evaluation(
            args.ask, decision.to_dict(), legs, corr,
            rfq_id=args.rfq_id, market_ticker=args.market_ticker,
        )
        print(json.dumps(decision.to_dict(), indent=2))
        return


if __name__ == "__main__":
    main()
