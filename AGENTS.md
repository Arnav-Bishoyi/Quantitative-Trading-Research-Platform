# Working on the Quantitative Trading Research Platform

The dashboard runs a simulated exchange. Python tools load individual stock histories and build a separate 100-stock research dataset. Historical replay, a backtesting API and UI, model training, and portfolio optimization are planned. Use [README.md](README.md) for current behavior and setup. The [frontend README](frontend/README.md) describes the Vite starter template.

## Trace a simulation

1. `frontend/src/App.tsx` collects settings. The dashboard defaults to 200 steps, seed 42, and 33 traders (20 noise, 3 market makers, 5 momentum, 5 value). It sends the total and the three specialist counts. The API assigns the remainder to noise traders. API limits are 1–100 traders and 1–1,000 steps. The API defaults to seed 0 and zero specialists.
2. `frontend/src/useSimulation.ts` posts start, pause and resume commands. It polls status every second and fetches full results when the serialized status changes, including step progress. Preserve its cancellation of stale requests and separate handling of connection and command errors.
3. `frontend/vite.config.ts` proxies only `/api/simulation`, stripping `/api`. The target defaults to `http://127.0.0.1:8000`. Compose sets `SIMULATION_API_TARGET` to `http://backend:8000` and exposes only port 5173.
4. `backend/api_prototype.py` is the main FastAPI entry point. It uses the router and lifespan from `backend/simulation_control_prototype.py`. One in-memory controller per app serves all clients. Its worker waits 50 ms before each synchronous step on the same event loop as the simulation routes. Restarting the backend clears the run.
5. A fixed $100 start works offline. For AAPL, MSFT, NVDA, TSLA or AMZN, `backend/stock_quotes.py` uses httpx to get a Yahoo Finance USD starting quote with a 60-second memory cache. A failed lookup (503) preserves the previous run. Resume keeps the original quote. All subsequent prices come from simulated trades.

Manual `GET /orders` and `POST /orders` use a separate lock-protected book. GET returns the original submissions, including orders that have since filled. These routes never affect the active simulation.

## Preserve exchange behavior

- Keep `backend/simulation/` independent of FastAPI and market data providers. In `simulation.py`, both `run()` and the controller use `step()`. Use the shared seeded NumPy generator for agent order and decisions so identical settings and starting prices reproduce a run.
- Each zero-based step expires orders (default lifetime 20 steps), computes one reference price, then shuffles agents. The reference blends the midpoint, or last price if either side is missing, with a 5% starting-price anchor. Agents cancel before deciding. Price history starts with the initial price and gains one entry per completed step.
- `order.py` defines orders and trades. `order_book.py` matches best price first, FIFO within a price. Fills use the resting price and incoming step. Matching mutates quantities, rests any remainder and returns trades to the simulation.
- The simulation maps order IDs to traders and updates both ledgers. Individual cash and inventory start at zero and may go negative. Totals stay conserved. Each step records traded shares and remaining depth on each side. A step without fills carries forward the last price with zero volume.

## Common changes

- For a trader type, implement `Agent.decide()` in `backend/simulation/agents.py` and optionally override `cancels()`. Return `OrderRequest` objects. Update `SimulationConfig`, `_build_agents()`, API count validation and conversion, the hook's request type, and the form's fields and total together.
- For result changes, keep Python dataclasses and Pydantic responses aligned with `useSimulation.ts`. Fixed starts omit `starting_quote`. Bid, ask and spread can be null. Ledger keys arrive as strings. `App.tsx` shows the latest 50 trades newest first and computes totals from the full run.
- `MarketCharts.tsx` lazy-loads with the first history data. Keep its Recharts axes in simulation steps, which have no fixed real-world duration. `index.css` defines theme variables and `App.css` handles responsive layout and reduced motion. [Dashboard screenshot](docs/images/dashboard.png) shows a completed run.
- `backend/Dockerfile` copies specific modules and packages. Include new runtime packages there when needed. Both `backend/app/` and `backend/strategies/` currently contain only empty package markers.

## Historical data and research

`backend/backtesting/data_loader.py` accepts one `HistoricalTicker` and inclusive dates. The yfinance adapter adds a day to the exclusive provider end date. Preserve sorted, unique exchange-local dates and gaps between sessions. Keep exactly the requested earlier bars in `history.warmup` and report performance only over `history.sessions`. Distinguish insufficient history and invalid data from temporary provider failures.

Validated JSON snapshots live under `data/backtesting/` relative to the working directory. Check request metadata on read and replace files atomically. Requests ending today or later in New York bypass the cache. Keep downloaded data, derived datasets and training artifacts out of Git.

### Offline dataset

- Run `PYTHONPATH=backend python -m backtesting.dataset --download` from the root to fetch a missing archive. Omit `--download` to require local input. Keep the build independent of API requests and simulation steps.
- In `backend/backtesting/universe.py`, membership includes `start` and excludes `stop`. The loader takes an inclusive end date. Preserve `security_id` across ticker changes and verify `archive.py` mappings before switching archive releases.
- In `features.py`, calculate trailing values per security before comparing eligible peers on the same date. Reset lookbacks after gaps. Keep the [offline tests](backend/tests/test_dataset.py) for retries, membership changes and future prices in sync with the builder.
- A failed rebuild can leave an older Parquet file in place. Follow the [dataset guide](docs/data-sources.md#build-and-inspect) to check the completion status and checksum in `data/training/manifest.json`.

### Planned research

- [Backtesting design](docs/backtesting-design.md) and [implementation plan](docs/backtesting-plan.md) cover the proposed interface, phases and acceptance examples. The single-ticker loader and offline dataset build are implemented. The plan uses decisions at close, fills at the next available open, whole shares, no borrowing or shorting, fees on fills and an independent buy-and-hold benchmark.
- [ML strategy](docs/ml-trading-strategy.md) proposes one shared supervised autoencoder and MLP per walk-forward window. Train offline, split all stocks by date, exclude labels crossing split boundaries and replay one ticker at a time. No model results exist yet.

## Development reference

Use the repository root. Docker uses Python 3.13 and Node 22. `docker compose up --build` rebuilds both services. Frontend sources are mounted live. Backend changes require a rebuild. Local Python imports expect `backend/` on the module path.

| Task | Command |
| --- | --- |
| Install dependencies | `python -m pip install -r backend/requirements.txt` and `npm --prefix frontend ci` |
| Start local services in separate terminals | `python -m uvicorn api_prototype:app --app-dir backend` and `npm --prefix frontend run dev` |
| Backend tests | `python -m pytest backend` |
| Frontend checks | `npm --prefix frontend run lint` and `npm --prefix frontend run build` |

API tests live directly under `backend/test_*.py`. Use `TestClient` as a context manager for simulation lifespan tests. `backend/tests/` covers agents, matching, simulation invariants, behavior across seeds and historical data. Keep tests offline with mocked quotes, synthetic providers and temporary cache directories. The frontend has no automated test suite.
