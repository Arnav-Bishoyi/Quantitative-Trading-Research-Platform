# Historical data for backtesting

The [current loader](../backend/backtesting/data_loader.py) validates and caches adjusted daily bars for one of five symbols per request. The larger dataset below is planned. Its membership, historical coverage and data provider still need verification.

## Proposed training universe

Target 100 US stocks across 11 sectors over ten years. The counts below are sampling targets for training. They do not set portfolio weights or change the five stocks on the simulation dashboard.

| Sector | Target stocks |
| --- | ---: |
| Information technology | 12 |
| Financials | 12 |
| Health care | 12 |
| Consumer discretionary | 10 |
| Industrials | 10 |
| Communication services | 8 |
| Energy | 8 |
| Consumer staples | 8 |
| Utilities | 7 |
| Real estate | 7 |
| Materials | 6 |
| **Total** | **100** |

At approximately 252 trading sessions per year, full coverage would yield about 252,000 stock-day observations before filtering. Listing dates, missing data, feature lookbacks and forward labels will reduce the usable count. The same company need not occupy a slot for all ten years.

### Selection and data quality

1. **Select as of each date.** Choose a review schedule and an eligibility rule before evaluation. For example, at each quarter-end rank stocks within their then-current sectors by trailing dollar volume. Apply the selection from the next session. Record the rule, source, effective dates, sector and stable company identifier so ticker changes are traceable.
2. **Keep historical membership.** Include companies that later left the universe or delisted. Avoid requiring ten complete years per stock. Verify how to handle delisting proceeds and open positions before scoring affected runs. Flag unresolved cases and report their impact. A list chosen from today's survivors can support a prototype, but results would be subject to survivorship bias.
3. **Verify source coverage.** The current price provider alone does not establish historical sector membership or delisting payouts. Identify sources for those records and verify coverage and permitted uses before building the full dataset. Record gaps or sector shortfalls explicitly.
4. **Build a reproducible snapshot.** Reuse per-symbol validation and caching. Fetch in bounded batches, retry transient failures and resume only missing requests. Track requested and received dates, provider, adjustment settings, missing sessions and exclusions by symbol. Keep prices and derived datasets out of Git.

Use the [ML strategy proposal](ml-trading-strategy.md#training-across-stocks) for feature construction and evaluation, and the [backtesting plan](backtesting-plan.md) for the proposed loader changes.

---

## Data provider notes

The current adapter uses [yfinance](https://github.com/ranaroussi/yfinance) for daily prices. It requests adjusted prices, validates the bars and caches completed date ranges locally. Keep downloaded market data outside version control. Use synthetic inputs for automated tests so provider outages and throttling cannot affect them.

Before expanding the universe, check for missing sessions, compare a sample of adjusted prices with a second source and document how each provider handles splits and dividends. The loader's provider interface allows the source to change without changing the strategy.

[Alpha Vantage](https://www.alphavantage.co/premium/), Alpaca and Tiingo are possible alternatives to investigate. Check historical coverage, rate limits, permitted uses and access to delisted securities before choosing a fallback.
