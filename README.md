# Quantitative Trading Research Platform

How does a trading strategy perform on historical prices, and what happens when it has to compete for fills in an order book? I’m building this platform to study both questions.

Today you can run a simulated exchange, change the mix of traders, and watch prices, spreads and volume change on the dashboard. You can also load individual stock histories from Python or build a 2016–2025 research dataset with 100 stocks per trading day.

I’m working toward [historical backtesting](docs/backtesting-plan.md) and [machine learning strategies](docs/ml-trading-strategy.md). The first research goal is to test whether a model trained across [100 US stocks](docs/data-sources.md#training-universe) can outperform simpler strategies after trading costs. Historical replay, model training and portfolio optimization are planned.

## Project origins

I proposed the market simulator idea for CS 222. The starting point for this repository is the [Algorithmic Trading Market Simulator](https://github.com/Arnav-Bishoyi/Algorithmic-Trading-Market-Simulator---CS222-Project), built as a team project.

I’m now developing the platform independently, with a focus on trading costs, risk and how well strategies perform on unseen data.

**Maintainer** — [Arnav Bishoyi](https://github.com/Arnav-Bishoyi)

## Running the project

### Start with Docker Compose

With Docker Desktop running, open a terminal in the repository root and run

```sh
docker compose up --build
```

Open [localhost:5173](http://localhost:5173). Once the dashboard shows **API connected**, select **Start simulation** to try the default run with 33 traders and 200 steps.

- **Stop the app** with `Ctrl+C` or run `docker compose down` from the repository root.
- **Restart** with `docker compose up`. Changes in `frontend/src/` appear automatically while the app runs. Use `--build` again after changing backend code or dependencies.

### Run locally without Docker

Use two terminals in the repository root. The Docker images use Python 3.13 and Node.js 22.

**Terminal 1** — Install the backend dependencies and start FastAPI.

```sh
python -m pip install -r backend/requirements.txt
python -m uvicorn api_prototype:app --app-dir backend
```

**Terminal 2** — Install the frontend dependencies and start Vite.

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open [the dashboard](http://localhost:5173). Vite forwards simulation requests to `http://127.0.0.1:8000` by default. Set `SIMULATION_API_TARGET` before starting Vite if the backend uses a different address.

## Market simulator

This simulator lets you explore how different trading strategies interact on a simulated stock exchange. Noise traders, market makers, momentum traders, and value traders submit orders to a shared limit order book. The exchange matches orders at the best available price and fills older orders first when prices are equal.

Use the dashboard to change the mix of traders and see how prices, trading volume, and the bid–ask spread evolve. For example, repeat a run with the same random seed and replace a few noise traders with market makers. Compare the spread and the number of shares available to buy or sell across the two runs.

![Market Simulator dashboard showing Apple (AAPL) price, volume, and order book depth over 1,000 simulated steps](docs/images/dashboard.png)

## Running a simulation

Under **Starting price**, keep **Fixed · $100.00** for an offline run or choose Apple (AAPL), Microsoft (MSFT), NVIDIA (NVDA), Tesla (TSLA), or Amazon (AMZN).

For a stock, the backend requests the latest regular-session USD quote from Yahoo Finance when you start the run. Quotes may be delayed and can come from the previous trading session. The dashboard shows the ticker, starting price, and quote time. After that, simulated traders determine every price. Pausing and resuming keeps the same starting quote.

Stock lookups require internet access and no API key. The backend caches each quote for 60 seconds. If a lookup fails, your previous run stays available. Retry or choose the fixed price.

Choose **1–1,000 steps** and **1–100 traders** across all four types. The dashboard starts with a random seed of `42`. To reproduce a run, use the same seed, starting price, and trader settings.

| Trader type | Default count | Behavior |
| --- | ---: | --- |
| Noise traders | 20 | Randomly buy, sell, or sit out a step. |
| Market makers | 3 | Replace their buy and sell quotes each step, adjusting prices based on inventory. |
| Momentum traders | 5 | Buy after a price rise or sell after a drop if the move exceeds a threshold. |
| Value traders | 5 | Buy below their estimate of fair value and sell above it when the gap is large enough. |

Use **Pause** and **Resume** to inspect a run. **Start new run** replaces the current results, even when paused. The backend keeps results in memory, so restarting it also clears them.

### What is a step?

A step is one round in which every trader gets a turn. The simulator removes expired orders, calculates a reference price, and shuffles the traders. As each trader acts, the order book matches compatible orders and updates the buyer's and seller's balances.

A step can produce zero, one, or many trades. Each step adds one point to the price chart. If no trade occurs, the price carries forward and volume is zero. A 200-step run covers steps `0` through `199`.

The API waits 50 milliseconds before each step. A default run takes at least 10 seconds, plus processing time. Steps have no fixed equivalent in real-world market time.

### Reading the dashboard

- **Best bid** is the highest open buy price. **Best ask** is the lowest open sell price. The **bid–ask spread** is the ask minus the bid. A dash means the quote or spread is unavailable.
- **Market price** tracks the last simulated trade price at the end of each step. Hover over the chart to inspect a step.
- **Volume and depth** shows shares traded during each step and shares still waiting to buy or sell at the end of that step. **Shares traded** at the top totals volume across the entire run.
- **Trade history** shows the latest 50 trades, newest first. Expand **Trader balances** to see each trader's cash and inventory.

## Architecture

```text
Browser (React dashboard)
   │  HTTP + JSON: polls /status every second, fetches /results when status changes
   ▼
Vite dev server  ── frontend container
   │  forwards /api/simulation/* to backend:8000
   ▼
FastAPI + SimulationController  ── backend container
   │  background task calls step() every 50 ms          │  on start, if a ticker is chosen
   ▼                                                     ▼
Simulation engine                                  StockQuotes ──► Yahoo Finance chart endpoint
  simulation loop → agents → order book            (one request, cached 60 s)
```

| Component | Location | Role | Interacts with | Built with |
| --- | --- | --- | --- | --- |
| Dashboard | `frontend/src/` | Collects run settings and draws the quote strip, price chart, volume and depth chart, trade history, and trader balances. | FastAPI, through the Vite proxy. Sends start, pause, and resume. | TypeScript, React, Vite, Recharts |
| API and simulation controller | `backend/api_prototype.py`, `backend/simulation_control_prototype.py` | Validates settings, holds the one active run, and advances it in a background task. | The dashboard, the simulation engine, and StockQuotes. | Python, FastAPI, Pydantic, uvicorn |
| Order book | `backend/simulation/order_book.py` | Matches orders by best price, then earliest time. Handles partial fills and cancels. | The simulation loop and the agents. | Python, sortedcontainers |
| Agents and simulation loop | `backend/simulation/agents.py`, `backend/simulation/simulation.py` | Each step, every trader decides on orders in a shuffled turn order. The loop expires old orders and tracks each trader's cash and shares. | The order book and the API controller. | Python, NumPy |
| Stock quotes | `backend/stock_quotes.py` | Gets one starting price for AAPL, MSFT, NVDA, TSLA, or AMZN. Nothing is fetched during a run. | The API controller and Yahoo Finance. | Python, httpx |
| Single-stock history | `backend/backtesting/data_loader.py` | Loads and validates adjusted daily prices and volume for one ticker. | Yahoo Finance by default and a local file cache. | Python, yfinance, Pydantic |
| Historical dataset | `backend/backtesting/dataset.py` | Checks trading dates and calculates stock and peer features for 100 stocks per session. | A local price archive, dated membership and the historical data loader. | Python, pandas, exchange-calendars, DuckDB |

The simulation engine has no web code in it, so it can be tested without starting the API. Docker Compose runs two containers: `frontend` (Node.js 22) and `backend` (Python 3.13).

## Load historical prices

The Python loader accepts one uppercase US equity symbol per request, including class shares such as `BRK-B`. Coverage depends on yfinance. The simulator still offers its original five starting quotes. After installing the backend requirements, run this example from the repository root.

```sh
PYTHONPATH=backend python - <<'PY'
from datetime import date
from backtesting.data_loader import HistoricalDataLoader

history = HistoricalDataLoader().load(
    "AAPL", date(2021, 1, 1), date(2025, 12, 31), warmup_sessions=50
)
print(len(history.warmup), "earlier sessions for the first signal")
print(len(history.sessions), "sessions to replay")
print(history.sessions[0])
PY
```

Both dates are inclusive. Each session has a date, adjusted open, high, low, close, and volume. Use `history.warmup` only for initial strategy calculations and `history.sessions` for performance reporting. The loader keeps gaps between trading days and raises an error if there are too few earlier sessions.

The first request needs internet access. Completed date ranges are cached under `data/backtesting/` in the working directory. An identical request can reuse that snapshot offline. To refresh it, remove the matching JSON file. Ranges ending today or later in New York time bypass the cache because prices can still change. Keep downloaded data out of Git.

## Build the historical dataset

From the repository root, with backend dependencies installed, run

```sh
PYTHONPATH=backend python -m backtesting.dataset --download
```

The first build downloads a public price archive (about 237 MB). Subsequent builds reuse it offline. The builder checks each stock against the exchange calendar and writes `data/training/panel.parquet` and `data/training/manifest.json`. If a rebuild fails, the previous Parquet file can still be on disk. Check that the manifest says `"status": "complete"` and that the file matches its checksum.

The first build produced 251,400 rows across 2,514 trading sessions. Each day includes 100 stocks from 11 research groups. Replacements bring the total to 112 distinct securities over ten years. The [dataset guide](docs/data-sources.md#build-and-inspect) shows how to verify the checksum and query a stock across a ticker change.

## Current state and limitations

- **Historical backtesting.** You can load prices and build the research dataset independently of the dashboard. The [next step](docs/backtesting-plan.md#2-define-a-reusable-strategy-interface) is a shared strategy interface. Historical replay, performance metrics and dashboard integration are still planned.
- **ML strategy.** `backend/strategies/` is empty. The [research plan](docs/ml-trading-strategy.md) proposes training one supervised autoencoder and multilayer perceptron on roughly ten years of daily data across [100 US stocks](docs/data-sources.md#training-universe). The first backtests would trade one stock at a time. The simulator would keep its five starting-quote options.
- **Manual orders.** `POST /orders` uses its own order book and has no effect on the simulation.
- **Saved runs.** Results live in memory and are cleared when the backend restarts.
- **Frontend tests.** The frontend has lint and build checks but no automated tests.

To add a trader type, subclass `Agent` in `backend/simulation/agents.py`, implement `decide()`, and add it in `Simulation._build_agents()`.

## Simulation API

When running the backend locally, open the [interactive API docs](http://127.0.0.1:8000/docs) to try the endpoints. Docker Compose exposes the dashboard only, so the API docs are unavailable on the host by default.

To reproduce the dashboard defaults, send this JSON body to `POST /simulation/start`. The API assigns any remaining slots in `trader_count` to noise traders, giving 20 in this example.

```json
{
  "trader_count": 33,
  "seed": 42,
  "num_steps": 200,
  "num_market_makers": 3,
  "num_momentum_traders": 5,
  "num_value_traders": 5
}
```

For a stock simulation, add `"symbol": "AAPL"` to the request body. The start, status, pause, and resume responses include `starting_quote` with the symbol, price in USD, and UTC timestamp (`as_of`). Omit `symbol` for the fixed $100 starting price.

| Endpoint | Purpose |
| --- | --- |
| `POST /simulation/start` | Start a run with the supplied settings. |
| `GET /simulation/status` | Check the run state and number of completed steps. |
| `POST /simulation/pause` | Pause a running simulation. |
| `POST /simulation/resume` | Continue a paused simulation. |
| `GET /simulation/results` | Read the full market history, trades, and trader balances so far. |

`POST /orders` and `GET /orders` use a separate order book. Manual orders have no effect on the simulation.

## Development checks

After installing the local dependencies, run these commands from the repository root.

```sh
python -m pytest backend
npm --prefix frontend run lint
npm --prefix frontend run build
```

## Project structure

```text
backend/             FastAPI routes, simulation controls, stock quotes, and tests
backend/simulation/  Trader strategies, order book, and simulation engine
backend/tests/       Simulation and historical data tests
backend/backtesting/ Historical prices, research universe, dataset build and features
backend/strategies/  Planned strategy library (empty)
frontend/            React and TypeScript dashboard built with Vite
docs/                Project documents, research notes, and designs
```
