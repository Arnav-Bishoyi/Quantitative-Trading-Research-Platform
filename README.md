# Quantitative Trading Research Platform

What happens to the bid–ask spread when four noise traders become market makers? Can a signal learned from historical prices earn enough to cover trading costs?

I’m building two tools to study those questions. The **simulated exchange** matches limit orders from four types of traders and records every fill. The **historical data pipeline** reconstructs a sample of 100 US stocks per trading session from 2016 through 2025 and calculates features using information through each close.

The [experiment below](#how-do-market-makers-affect-the-spread) addresses the first question. The second is open. Historical replay, portfolio accounting and model training are [planned](#research-roadmap).

[Quick start](#quick-start) · [Reproducible experiment](#how-do-market-makers-affect-the-spread) · [Architecture](#architecture) · [Matching engine](#limit-order-book) · [Dataset](#build-the-historical-dataset) · [API](#simulation-api) · [Future research](#future-research-directions)

![Dashboard showing a completed 1,000-step AAPL simulation, market depth, trades and trader inventories](docs/images/dashboard.png)

## Quick start

From the repository root, start the dashboard and FastAPI server with Docker Compose.

```sh
docker compose up --build
```

Open [localhost:5173](http://localhost:5173), wait for **API connected** and select **Start simulation**. The default run uses a fixed USD 100 starting price, seed 42, 33 traders and 200 steps. It needs no market data connection. Use **Pause** to inspect balances and **Resume** to continue. Starting a new run replaces the current one, even when paused.

Compose exposes only the dashboard. Frontend source changes reload automatically. Rebuild after changing backend code or dependencies. Run `docker compose down` to stop both services.

<details>
<summary>Run locally or install just the Python research tools</summary>

The Docker images use Python 3.13 and Node.js 22. Run the following commands from the repository root in a POSIX shell.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

The simulation experiment and historical data commands below need only the Python environment. To run the dashboard locally, start the API in this terminal.

```sh
python -m uvicorn api_prototype:app --app-dir backend
```

Start Vite in a second terminal.

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

The Vite proxy defaults to `http://127.0.0.1:8000`. Set `SIMULATION_API_TARGET` before starting Vite to use another backend address.

</details>

## How do market makers affect the spread?

Keep the population at 33 traders. Fix five momentum traders and five value traders, then replace noise traders with market makers. Each configuration runs for 300 steps from USD 100 with seeds 0 through 7.

| Noise traders | Market makers | Mean spread (USD) | Std. dev. of price changes (USD) | Mean shares traded per step |
| ---: | ---: | ---: | ---: | ---: |
| 22 | 1 | 0.1588 | 0.2072 | 42.2621 |
| 20 | 3 | 0.1449 | 0.1679 | 41.4942 |
| 18 | 5 | 0.1324 | 0.1408 | 42.0758 |

In these runs, the average spread narrowed by **2.64 cents** between the first and last configurations. Price changes also became less variable, while mean volume stayed close to 42 shares per step. The comparison changes both the supply of two-sided quotes and the amount of random order flow. It measures the effect of changing the mix inside this model.

<details>
<summary>Reproduce the 24 runs without starting the API</summary>

Each run contributes equally. The spread average includes only steps with both a bid and an ask. Price variability is the population standard deviation of 299 consecutive differences in end-of-step prices, in dollars per share. Volume includes zero-trade steps. The table was generated with Python 3.13.16 and NumPy 2.5.5.

```sh
PYTHONPATH=backend python - <<'PY'
from statistics import mean, pstdev
from simulation.simulation import Simulation, SimulationConfig

def measure(makers, seed):
    config = SimulationConfig(
        seed=seed, num_steps=300, num_noise_traders=23 - makers,
        num_market_makers=makers, num_momentum_traders=5, num_value_traders=5,
    )
    history = Simulation(config).run().history
    spreads = [s.spread for s in history if s.spread is not None]
    changes = [b.price - a.price for a, b in zip(history, history[1:])]
    return mean(spreads), pstdev(changes), mean(s.volume for s in history)

for makers in (1, 3, 5):
    runs = [measure(makers, seed) for seed in range(8)]
    print(makers, *(round(mean(metric), 4) for metric in zip(*runs)))
PY
```

</details>

## Architecture

```mermaid
flowchart TB
    subgraph sim["Simulated exchange"]
        UI["React + TypeScript + Recharts"] <-->|"Commands and polling via Vite"| API["FastAPI controller"]
        Quote["Yahoo Finance quote"] -->|"Optional starting price"| API
        API -->|"step()"| Engine["Simulation"]
        Engine -->|"Shuffled turns"| Agents["Trading agents"]
        Agents -->|"Cancellations and order requests"| Engine
        Engine -->|"Limit orders"| Book["Price levels and FIFO queues"]
        Book -->|"Fills"| Engine
        Engine -->|"History, trades and ledgers"| API
    end
    subgraph data["Historical research"]
        YF["yfinance"] --> Loader["HistoricalDataLoader"]
        Archive["Local price archive"] --> Loader
        Universe["Dated membership + XNYS sessions"] --> Builder["Dataset builder"]
        Loader -->|"Validated daily bars"| Builder
        Loader <-->|"Per-request snapshots"| Cache["JSON cache"]
        Builder --> Features["Rolling and peer features"]
        Features --> Output["Parquet panel + manifest"]
    end
```

A simulation step gives every agent one turn. It has no fixed duration in market time. A historical row represents one security on one exchange session. A simulated last-trade series alone cannot supply the daily open, high, low, close, volume and peer observations used by the historical features.

## Limit order book

[`OrderBook`](backend/simulation/order_book.py) stores bids and asks in separate `SortedDict` instances. Each price maps to a `deque` of [orders](backend/simulation/order.py) in arrival order. An order ID index points to resting orders.

A buy crosses when its limit reaches the lowest ask. A sell crosses when its limit reaches the highest bid. The incoming order fills against the oldest order at the best eligible price. Each fill executes at the **resting order’s price** and takes the incoming order’s step as its timestamp. Arrival order breaks ties even when several orders share a timestamp.

For example, suppose the following asks are resting when a buy for **10 shares at a limit of 100.05** arrives.

| Resting sell order | Ask | Available | Filled | Remaining |
| --- | ---: | ---: | ---: | ---: |
| A, first in queue | 100.00 | 3 | 3 | 0 |
| B, second in queue | 100.00 | 5 | 5 | 0 |
| C | 100.04 | 6 | 2 | 4 |
| D | 100.06 | 8 | 0 | 8 |

The buyer pays 1,000.08 for 10 shares, an average of 100.008 per share. Order C retains its place at the front of its queue. If the buy had exceeded all eligible liquidity, its remainder would have joined the bid queue at 100.05.

**Computational cost.** Appending to a FIFO queue and removing its head take constant time. A sweep visits each matched order and removes exhausted price levels from the sorted map. Cancellation finds an order by ID in expected constant time, but removing it from the middle of a queue can scan the entire level. Each market maker also scans resting orders for its own quotes, and the depth calculation sums all remaining quantities each step.

## Simulation dynamics

[`Simulation.step()`](backend/simulation/simulation.py) is shared by the Python experiment and the API worker. One seeded NumPy generator controls turn order and trader randomness.

1. **Expire orders.** With the default lifetime, an order submitted at step 0 expires before trading at step 20 if it is still resting.
2. **Set one reference price.** Let $M_t$ be the midpoint after expiry, falling back to the last trade when either side is empty. Before the first fill, the fallback is the starting price $P_0$. The reference is $R_t = (1-\alpha)M_t + \alpha P_0$, with $\alpha = 0.05$.
3. **Shuffle and execute.** Each agent cancels orders before deciding. All agents use the same reference for the step, but later agents see the book after earlier trades. The engine assigns order IDs, matches each request immediately and posts fills to both ledgers.
4. **Record the close of the step.** Price is the last fill, carried forward if nothing trades. Volume counts executed shares once. Bid and ask depth sum resting shares across all levels. The spread is undefined when either side is empty.

### Agent decision rules

The [four agent implementations](backend/simulation/agents.py) return limit order requests. The table uses dashboard counts and default strategy parameters.

| Agent | Count | Decision |
| --- | ---: | --- |
| Noise | 20 | Submit with probability 0.5. Choose the side uniformly, draw 1–10 shares and add Gaussian noise with standard deviation 0.50 to the reference price. |
| Market maker | 3 | Cancel outstanding quotes, then offer five shares on each side of an inventory-adjusted center. |
| Momentum | 5 | Compare the latest completed price with the price five steps earlier. Buy above a +0.2% return, sell below −0.2%, otherwise wait. |
| Value | 5 | Use the starting price as fair value. Buy when the reference is more than 0.2% below fair value and sell when it is more than 0.2% above. |

For a market maker holding $I_t$ shares, the quote center and prices before rounding and tick constraints are

$$
c_t = R_t - \lambda I_t,\qquad b_t = c_t - \delta,\qquad a_t = c_t + \delta.
$$

With $\lambda = 0.01$ and half-spread $\delta = 0.10$, a trader long 20 shares at a reference of 100 quotes **99.70 bid and 99.90 ask**. Moving both quotes down makes selling inventory more likely. The implementation floors the bid at one cent and keeps the ask at least one cent above the bid.

Momentum and value traders draw a base quantity of 1–10 shares. Value traders scale that quantity by $\min(6, 1 + |P_0-R_t|/(0.01P_0))$ and round down to whole shares. A 2% gap therefore triples the base quantity. Both types place buy limits 0.20 above the reference or sell limits 0.20 below it, subject to rounding and the minimum tick. Immediate execution still depends on available opposing orders.

### Accounting and model limits

For a fill of $q$ shares at price $p$, the buyer’s cash and inventory change by $(-pq,+q)$ and the seller’s by $(+pq,-q)$. Aggregate cash and inventory stay constant. Individual ledgers start at zero and can go negative. The simulator imposes no funding or short-sale constraints, and a trader’s cash balance alone omits the value of its inventory.

## Historical research

### Build the historical dataset

With the backend dependencies installed, run the builder from the repository root.

```sh
PYTHONPATH=backend python -m backtesting.dataset --download
```

The first run downloads the [bulk price archive](https://github.com/Johnbrick123/sp500-data) to `data/sources/prices.parquet` (about 237 MB). Subsequent runs reuse the local file. Omit `--download` to require an existing archive. The dashboard never initiates a build.

| Initial snapshot | Verified coverage |
| --- | ---: |
| First and last sessions | 2016-01-04 to 2025-12-31 |
| Trading sessions | 2,514 |
| Securities per session | 100 across 11 research groups |
| Distinct security IDs | 112 |
| Unique security-date rows | 251,400 |
| Rows with all features available | 249,160 |

**Membership and identity.** The [universe](backend/backtesting/universe.py) starts with a 2015 company snapshot and selects large companies within each group. Twelve replacements keep the daily population at 100. A membership interval includes its start and excludes its stop. A rename preserves `security_id` even as `ticker` changes. For example, FB and META form one series. A replacement starts a new history.

**Validation and recovery.** The [archive adapter](backend/backtesting/archive.py) scales each OHLC price by the ratio of adjusted close to close and retains reported volume. The [builder](backend/backtesting/dataset.py) compares each interval with the XNYS exchange calendar. Missing sessions, duplicate dates and invalid bars block publication. Rerunning reuses validated intervals for the same archive and retries failed work.

**Reproducibility.** The builder writes `data/training/panel.parquet` and a `manifest.json` with coverage, failures and SHA-256 checksums. A failed rebuild can leave an older panel on disk. Follow the [verification and DuckDB query example](docs/data-sources.md#build-and-inspect) to check completion and the file digest. Keep the archive and manifest together to reproduce a snapshot. Generated market data stays out of Git.

**Selection limits.** Retaining firms that later exited reduces reliance on today’s survivors. The sample still favors established large companies, and the research groups are fixed at formation. Official sector classifications can change. Membership dates alone cannot tell a portfolio how to settle an acquisition or delisting. See [selection rules and source limitations](docs/data-sources.md#selection-and-data-quality).

### Feature engineering

[`close_features`](backend/backtesting/features.py) first computes trailing statistics within each security’s continuous history. It then compares eligible stocks on the same date. A gap or new entry resets the lookback. The first 20 observations for each of the 112 securities lack a full 20-session return history, accounting for the 2,240 rows with incomplete features.

For adjusted close $C_{i,t}$ and the set $G_{i,t}$ of **other** group members with valid daily returns, the trailing return and group-relative signal are

$$
r_{i,t}^{(h)} = \frac{C_{i,t}}{C_{i,t-h}}-1,\qquad
s_{i,t} = r_{i,t}^{(1)} - \frac{1}{|G_{i,t}|}\sum_{j\in G_{i,t}} r_{j,t}^{(1)}.
$$

A stock that rises 2% when its peers average 3% has a sector-relative return of −1 percentage point. Excluding the stock from its own benchmark matters most in small groups.

| Feature family | Calculation at the close |
| --- | --- |
| Returns and range | Trailing 1-, 5- and 20-session returns and the daily range $(H_t-L_t)/C_t$ |
| Volume and risk | Relative volume divides the current volume by its 20-session mean. Volatility is the sample standard deviation of 20 daily returns. |
| Sector comparison | Daily return relative to the other group members and the number of valid peers |
| Market context | Percentile rank of 20-session return, fraction of positive daily returns, valid return count and volatility relative to the cross-sectional median |

Sector comparisons require two valid peers. Market comparisons require three valid observations. Undefined ratios and insufficient history stay null. The [column reference](docs/data-sources.md#panel-columns) lists the stored fields. Forward training labels are still planned.

### Load historical prices

For a single stock, [`HistoricalDataLoader`](backend/backtesting/data_loader.py) uses yfinance by default. Both dates are inclusive. The loader accepts uppercase US equity symbols, including share classes such as `BRK-B`, subject to provider coverage.

```sh
PYTHONPATH=backend python - <<'PY'
from datetime import date
from backtesting.data_loader import HistoricalDataLoader

history = HistoricalDataLoader().load(
    "AAPL", date(2021, 1, 1), date(2025, 12, 31), warmup_sessions=50
)
print(len(history.warmup), "earlier sessions for the first signal")
print(len(history.sessions), "sessions in the requested period")
print(history.sessions[0])
PY
```

Keep `history.warmup` separate from the period used to report performance. The loader raises `InsufficientHistory` when an otherwise valid period lacks the requested earlier sessions. Completed requests are cached in `data/backtesting/`. Ranges ending today or later in New York bypass the cache because prices can still change.

## Simulation API

[FastAPI](backend/api_prototype.py) creates one [controller](backend/simulation_control_prototype.py) per app instance. All clients share the in-memory run. The worker waits 50 ms before each synchronous step on the same event loop as the simulation routes. Restarting the backend clears the run.

| Endpoint | Behavior |
| --- | --- |
| `POST /simulation/start` | Validate 1–100 traders, 1–1,000 steps and a nonnegative seed. Assign unallocated slots to noise traders. |
| `GET /simulation/status` | Return state, completed steps, run settings and the starting quote when present. |
| `POST /simulation/pause` | Suspend a running simulation between steps. |
| `POST /simulation/resume` | Continue the paused run with its existing book, ledgers and random generator state. |
| `GET /simulation/results` | Return the full step history, trades and trader ledgers so far. |

The [React hook](frontend/src/useSimulation.ts) polls status once per second and fetches results when the serialized status changes, including step progress. [Vite](frontend/vite.config.ts) strips `/api` from `/api/simulation/*` requests. The [dashboard](frontend/src/App.tsx) displays the newest 50 trades and computes totals from the full run.

<details>
<summary>Example request, starting quotes and error handling</summary>

With the local API running, open [interactive docs](http://127.0.0.1:8000/docs) or send this body to `POST /simulation/start` to reproduce the dashboard defaults.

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

Omitting `symbol` selects the fixed USD 100 price. Add `"symbol": "AAPL"` to initialize from [Yahoo Finance](backend/stock_quotes.py). The five supported symbols are AAPL, MSFT, NVDA, TSLA and AMZN. The service caches regular-session USD quotes for 60 seconds. A quote may be delayed or come from the previous session. After initialization, the simulated traders determine prices.

The status response includes the symbol, price and UTC `as_of` time for a quoted run. A failed lookup returns HTTP 503 and preserves the previous run. Invalid state transitions return 409 and invalid configurations return 422. The separate `GET /orders` and `POST /orders` routes use their own book. Manual orders cannot enter the simulation.

</details>

## Development checks

Run these commands from the repository root after installing the local dependencies.

```sh
python -m pytest backend
npm --prefix frontend run lint
npm --prefix frontend run build
```

- [Order book tests](backend/tests/test_order_book.py) cover price and time priority, partial fills, cancellations and sweeps across price levels.
- [Simulation tests](backend/tests/test_simulation.py) check seeded repeatability, conservation of cash and shares, and agreement between step volume and fills. Across multiple seeds they compare spreads, price variability and lag-one autocorrelation. Some runs disable the reference-price anchor to isolate the effect of value traders.
- [Controller tests](backend/test_simulation_control_prototype.py) compare the API’s final results after pause and resume with an uninterrupted Python run.
- [Loader tests](backend/tests/test_data_loader.py) and [dataset tests](backend/tests/test_dataset.py) use synthetic data and mocked providers. They check cache recovery, calendar gaps and membership changes. One test changes a future price and verifies that all earlier feature rows remain identical.

The frontend has lint and build checks. It has no automated browser or component test suite.

## Research roadmap

| Stage | Status | Scope |
| --- | --- | --- |
| Exchange and dashboard | Implemented | Four agents, limit order matching, run controls, charts and ledgers |
| Historical data | Implemented | Single-stock loader, dated universe, validated panel and trailing features |
| [Strategy interface](docs/backtesting-plan.md#2-define-a-reusable-strategy-interface) | Next | Separate target positions from order sizing and fills. Start with buy and hold, moving-average crossover and momentum. |
| [Historical replay](docs/backtesting-design.md) | Planned | Track cash, positions, fees and equity for a strategy and a benchmark. Expose both through FastAPI and the dashboard. |
| [Model evaluation](docs/ml-trading-strategy.md) | Proposed | Compare supervised forecasts with simpler rules on unseen dates after costs. |
| [Portfolio and execution research](docs/backtesting-plan.md#after-the-first-release) | Later | Allocate shared capital across stocks and study how order book liquidity affects fills. |

## Future research directions

These are proposed experiments. The first question is whether a more complex strategy can improve net returns and annualized Sharpe across multiple stocks and time periods while staying within drawdown and inference latency limits set before evaluation.

### 1. Historical backtesting and statistical benchmarks

Start with one stock per replay. Give each strategy the same starting cash, trading dates and commission schedule. A decision made after the close would trade whole shares at the next available open. Mark holdings at each close and compare cash, buy and hold, moving-average crossover and momentum using net return, maximum drawdown, annualized Sharpe, turnover and fees. Then repeat with adverse spread and slippage assumptions to see which results survive higher costs.

**Why the execution clock matters.** A decision at close $t$ can first trade at open $t+1$. Its one-session target is $O_{t+2}/O_{t+1}-1$. The 20-session target needs the open at $t+21$, so even a training row dated before a test window can leak test prices. The [walk-forward plan](docs/ml-trading-strategy.md#walk-forward-evaluation) excludes labels that cross split boundaries and keeps every stock on a given date in the same split.

### 2. Supervised learning and ensemble methods

Train a **supervised autoencoder and multilayer perceptron (MLP)** jointly across stocks in each walk-forward window. A decoder would reconstruct clean inputs from the encoding, while an auxiliary prediction head would learn future returns. The MLP would combine the original standardized features with the encoding to forecast 1-, 5- and 20-session returns. Only the one-session forecast would drive trades. Compare against a linear model and a plain MLP, then remove reconstruction and the longer-horizon targets in turn to measure what each contributes.

The [follow-up experiments](docs/ml-trading-strategy.md#later-experiments-in-order) build on those comparisons.

1. **LightGBM ensemble.** Train trees on the same dates and features. Compare each model alone with an equal blend of their one-session forecasts.
2. **Market regime detection.** Use trailing volatility and trend to classify market conditions. Fit thresholds on training dates and report performance by regime before testing changes in exposure.
3. **Dynamic ensemble weighting.** Compare fixed weights with bounded weights based on recent out-of-sample errors. Update weights only after the corresponding returns become observable. Track turnover and the delay in adapting to regime changes.

**Compute and latency.** Benchmark repeated fits on a CPU and an [NVIDIA A100 or H200 allocation](docs/ml-trading-strategy.md#training-hardware) using identical splits. Record training time, peak memory and data transfer costs. For one stock and the full daily universe, report median and 95th-percentile latency separately for model inference and the full path from feature preparation to the risk decision.

### 3. Portfolio optimization and risk management

The first [position-sizing rule](docs/ml-trading-strategy.md#from-forecast-to-position) would cap long exposure, require expected entry profits to exceed round-trip costs plus a margin, and recheck affordability at the fill. A drawdown breach would override the forecast, queue an exit and block new exposure for the rest of the run.

Multi-stock experiments would give all positions **one shared cash balance**. Compare allocation and rebalancing rules under stock and sector exposure limits. Measure whether diversification reduces drawdowns enough to justify the extra turnover and fees. Independent single-stock replays cannot answer that question.

### 4. ML agents and order book execution

The simulator records steps without a fixed duration, while the proposed forecasts use daily bars and peer observations. First define comparable inputs and train or validate a model on them. Then [adapt the strategy to the exchange](docs/ml-trading-strategy.md#where-this-fits-in-the-backend) with a funded agent that converts target positions into limit orders, tracks outstanding orders and updates inventory from actual fills.

Hold the decision rule fixed and vary the trader mix. Compare fill rates, time to fill, execution prices and the gap between target and actual inventory when orders fill only partially.

**Reinforcement learning and Transformers are deferred.** Revisit reinforcement learning once the simulator can support a credible execution objective and reward. Test Transformers if the supervised comparisons reveal a need for longer sequences that could justify their training and inference costs.

## Project origins

I proposed the market simulator for CS 222 and built the original [Algorithmic Trading Market Simulator](https://github.com/Arnav-Bishoyi/Algorithmic-Trading-Market-Simulator---CS222-Project) with a team. I’m developing this platform independently, extending the simulator with historical data infrastructure and research on trading costs, execution and out-of-sample performance.

**Maintainer** — [Arnav Bishoyi](https://github.com/Arnav-Bishoyi)
