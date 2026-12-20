# Crypto Day-Trading Sniper

Low-risk, incremental, probability-filtered day-trading system focused on candlestick patterns + confluence + strict risk management.

**Educational / research framework only.**  
Crypto trading involves substantial risk of loss. This is not financial advice. Paper-trade extensively before considering real capital.

## Features

- Candlestick pattern detectors (engulfing, pin bars)
- Concrete probability scoring (0–100) with confluence factors
- Structure-based stops with ATR fallback + clamps
- Partial take-profits + ATR trailing stops
- Higher-timeframe bias adjustment
- Production-grade paper broker (fees, slippage, positions, PnL)
- Real ATR feature cache
- Telegram + Discord alert hooks
- Daily performance summary writer (JSON + Markdown)
- State persistence (save / restore)
- Live candle feed + scheduler loop (ccxt)

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate   # or .venv\\Scripts\\activate on Windows
pip install -r requirements.txt
python run_paper.py
```

## Project Layout

```
crypto-sniper/
├── config/settings.py
├── data/feed.py + atr_cache.py
├── patterns/detectors.py
├── scoring/probability.py
├── analysis/htf_bias.py
├── risk/position_sizing.py + stops.py
├── execution/paper_broker.py + trade_manager.py
├── live/scheduler.py + alerts.py
├── persistence/state.py
├── reporting/daily_summary.py
├── tests/
└── run_paper.py
```

## Risk Defaults

- Risk per trade: 0.35% of equity
- Max open risk: 1.2%
- Daily loss limit: 1.5%
- Score threshold: 74
- Max trades per day: 8

Tune these in `config/settings.py`.

## Tests

```bash
pytest tests/ -v
```

## Disclaimer

This system is a research and paper-trading framework. Most retail day traders lose money. Past simulated results do not guarantee future performance. Never risk capital you cannot afford to lose.

## Android / Mobile

The control GUI is a mobile-first PWA.

### On your phone (recommended)
1. Run the server on a machine reachable from the phone (or Termux on the phone itself).
2. Open `http://<ip>:8000` in Chrome.
3. Menu → Add to Home Screen. It installs as a standalone app.

### Run fully on Android (Termux)

```bash
pkg update && pkg install python git
git clone https://github.com/myaiplug/crypto-day-trading-sniper
cd crypto-day-trading-sniper
pip install -r requirements.txt
python run_gui.py
```

Then open `http://127.0.0.1:8000` in the phone browser and add to home screen.

Touch targets, safe-area insets, and WebSocket reconnect are handled for Android.

## Kalshi Combo Edge Engine (Research / Paper Only)

The `kalshi_combo/` package adds correlated BTC/ETH 15-minute combo probability simulation, Kalshi market discovery, explicit combo-market creation, RFQ requests, quote collection, and a SQLite research ledger. It does not modify the existing spot-trading scorer or submit/accept orders.

See [Kalshi Combo Engine Guide](docs/KALSHI_COMBO_ENGINE.md).

Quick start:

```bash
python -m pip install -r requirements.txt
python -m kalshi_combo.cli discover
```

### Shared Kalshi credentials with Pairlock

The canonical environment contract matches Pairlock. Store it in `.env.local` or `.env` for local runs, or configure the same names as protected environment variables on the deployment platform:

```dotenv
KALSHI_ENV=demo
KALSHI_KEY_ID=your-demo-key-id
KALSHI_PRIVATE_KEY_PEM="-----BEGIN PRIVATE KEY-----\\n...\\n-----END PRIVATE KEY-----"
```

For local file-based setups, `KALSHI_PRIVATE_KEY_PATH` remains supported. The legacy `KALSHI_API_KEY_ID` and `KALSHI_DEMO` names are also supported. If both `KALSHI_ENV` and `KALSHI_DEMO` are present, `KALSHI_ENV` takes precedence. The client loads `.env.local` first and `.env` second without overwriting variables already present in the process environment.

The Python client supports both RSA-PSS and Ed25519 keys, matching Pairlock's signing implementation. Combo-market creation is disabled unless `KALSHI_COMBO_MARKET_CREATION_ENABLED=true`; RFQ creation is disabled unless `KALSHI_RFQ_ENABLED=true`. Both operations reject production mode. No quote-acceptance, confirmation, or order-submission methods exist in this package.

Never commit private keys or API credentials. Keep Demo and production keys separate.
