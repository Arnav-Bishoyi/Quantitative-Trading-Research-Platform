# Historical backtesting design

The [data loader](../backend/backtesting/data_loader.py) is implemented. The replay loop, strategy interface, metrics and API below are proposed. The [implementation plan](backtesting-plan.md) tracks their status.

## Purpose

Replay recorded daily prices to evaluate a trading strategy against buy and hold. The simulated exchange generates its own prices through order matching. Sharing the decision rule across these environments would let us study how execution affects results when the required inputs are available in both.

## Inputs

A backtest request contains:

| Field | Example | Notes |
|---|---|---|
| `ticker` | `"AAPL"` | One stock per run |
| `start_date`, `end_date` | `"2021-01-01"`, `"2025-12-31"` | Daily bars |
| `strategy` | `"moving_average_crossover"` | Name from the shared strategy library |
| `params` | `{"short_window": 20, "long_window": 50}` | Strategy-specific |
| `starting_cash` | `10000` | |
| `commission` | `1.00` | Flat fee per trade |

## Proposed replay

1. **Load data.** Fetch daily OHLCV data with yfinance and cache it locally in `data/` (already in `.gitignore`, so downloaded Yahoo data is never committed). Use adjusted prices so stock splits do not look like crashes (see the [data notes](data-sources.md)).
2. **Run the strategy day by day.** On each day, the strategy sees only data up to that day and returns a target of invested or in cash. The execution module calculates the number of whole shares.
3. **Fill orders on the next day's open.** If the target position changes, the trade executes at the next day's opening price, plus commission. This avoids using information the strategy could not have known.
4. **Track the portfolio.** Record cash, shares held, and total value each day.
5. **Compute metrics.** Total return, maximum drawdown, Sharpe ratio (annualized, 252 trading days, risk-free rate 0), number of trades, and the same metrics for buy-and-hold as a benchmark.

## Output

This illustrative response shows the fields the dashboard could use. The numbers are examples.

```json
{
  "metrics": {"total_return": 0.18, "max_drawdown": -0.12, "sharpe": 0.9, "num_trades": 14},
  "benchmark": {"total_return": 0.25, "max_drawdown": -0.20, "sharpe": 0.8},
  "equity_curve": [{"date": "2021-01-04", "value": 10000.0}],
  "trades": [{"date": "2021-02-10", "side": "buy", "price": 135.2, "quantity": 10}]
}
```

## Backend components

- [Historical data loader](../backend/backtesting/data_loader.py) and [offline dataset builder](../backend/backtesting/dataset.py) — implemented
- `backend/backtesting/engine.py`: the day-by-day backtest loop
- `backend/backtesting/metrics.py`: return, drawdown, and Sharpe calculations
- `backend/strategies/`: strategies shared with the simulation engine
- `backend/tests/test_backtesting.py`: tests using small fake datasets, never live downloads

## Proposed integration

- **FastAPI** would validate a request to `POST /backtests` and run each backtest independently of the active simulation.
- **React and Recharts** would plot the strategy and benchmark together and display the trades that explain changes in portfolio value.
- **Market simulation** would use an adapter to convert target positions into limit orders. Daily features would need a compatible source before a model could run against the simulated order book.

The [ML research plan](ml-trading-strategy.md) describes the proposed model, the trading decision and the evaluation criteria.
