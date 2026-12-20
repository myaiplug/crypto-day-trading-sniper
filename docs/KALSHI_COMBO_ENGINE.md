# Kalshi Combo Edge Engine

This module extends the existing Crypto Day-Trading Sniper without changing its spot-trading probability scorer or paper broker.

## Safety boundary

- Market discovery is read-only.
- Creating a multivariate market and requesting an RFQ are explicit authenticated commands.
- RFQ creation requests quotes only. It does not accept quotes or create an executed position.
- This milestone intentionally contains no quote acceptance, confirmation, order placement, cancellation, or withdrawal method.
- All model evaluations are written to SQLite for later calibration.

## Install

```powershell
python -m pip install -r requirements.txt
```

For authenticated API actions, set:

```powershell
$env:KALSHI_API_KEY_ID = "your-key-id"
$env:KALSHI_PRIVATE_KEY_PATH = "C:\path\to\kalshi-private-key.pem"
$env:KALSHI_DEMO = "true"
```

Set `KALSHI_DEMO=false` only when deliberately switching to production. Do not commit private keys or API credentials.

## Commands

```powershell
python -m kalshi_combo.cli discover
python -m kalshi_combo.cli create-combo --collection COLLECTION_TICKER --markets-json selected_markets.json
python -m kalshi_combo.cli request-rfq --market-ticker GENERATED_COMBO_TICKER --contracts 1.00
python -m kalshi_combo.cli collect-quotes --rfq-id RFQ_UUID
python -m kalshi_combo.cli evaluate --legs-json legs.json --correlation-json correlation.json --ask 0.50
```

`selected_markets.json` is an array of two or three objects with `market_ticker` and `event_ticker`. The collection ticker must come from Kalshi's current collection catalog. No ticker is guessed by this code.

The legs JSON is an array of two or three objects:

```json
[
  {"market_ticker":"BTC_MARKET","side":"yes","spot":100000,"strike":99500,"sigma_ps":0.00002,"secs_left":600},
  {"market_ticker":"ETH_MARKET","side":"yes","spot":3500,"strike":3475,"sigma_ps":0.000025,"secs_left":600}
]
```

`sigma_ps` means log-return volatility per square-root second. It must be estimated from actual short-horizon price observations. The correlation matrix order must match the legs order.

## Model

The simulator estimates the joint terminal settlement probability using correlated lognormal returns. The stress run increases volatility and applies a common Student-t shock with three degrees of freedom. The decision uses the lower of the base/stress probabilities and then a 95% Wilson lower confidence bound. This is a conservative research filter, not a calibrated forecast.

The fee rate defaults to 7% of price times one-minus-price, rounded up to a cent per contract. This is only a configurable estimate. Verify the live fee schedule for the specific combo market before using the edge as a real trading decision. The current model also does not yet include slippage, quote expiry, partial-fill behavior, or market-specific fee exceptions.

## Database

Default journal: `data/kalshi_combos.sqlite3`

Tables: `rfqs`, `quotes`, `evaluations`, `outcomes`.

A positive simulated edge is a paper candidate only. It is not a live trading instruction.
