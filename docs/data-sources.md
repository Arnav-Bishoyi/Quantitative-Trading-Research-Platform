# Historical data for backtesting

The [single-ticker loader](../backend/backtesting/data_loader.py) uses yfinance by default. It accepts one to five uppercase letters with an optional hyphen and class letter. A valid symbol format does not guarantee the provider has data. Dates are inclusive.

The [offline builder](../backend/backtesting/dataset.py) uses a separate bulk archive with prices for former constituents. Neither path changes the simulator's five starting quotes.

## Build and inspect

Install [backend requirements](../backend/requirements.txt) and run the following from the repository root.

```sh
PYTHONPATH=backend python -m backtesting.dataset --download
```

The first run saves the [sp500-data price release](https://github.com/Johnbrick123/sp500-data/releases/tag/data) at `data/sources/prices.parquet`. A later run reuses that file, even with `--download`. Omit the flag to require local input. Use `--archive PATH` and `--output DIRECTORY` for a separate snapshot.

- The download retries transient errors up to three attempts. A failed transfer restarts from the beginning. Only a readable Parquet file with the required columns replaces the temporary download.
- The builder loads one membership interval at a time through the [provider interface](../backend/backtesting/data_loader.py). It checks the full date set against the XNYS calendar, including holidays and exceptional closures. Missing, duplicate, unexpected or invalid bars block publication. Prices are never filled across dates or stocks.
- The manifest records progress and failures. Fix the source or mapping and rerun. Valid intervals in `data/backtesting/` are reused for the same archive digest, adapter version, security ID and dates. A previous panel can remain on disk if a rebuild fails. Use only a complete manifest with a matching panel digest.
- Keep the raw archive, cache, panel and manifests under ignored `data/`. The upstream release changes over time. Preserve the original archive and manifest for reproducibility. Confirm each vendor's permitted uses before sharing data or using it outside local research.

Example query from the repository root after a successful build

```python
import json
from hashlib import file_digest
from pathlib import Path

import duckdb

directory = Path("data/training")
report = json.loads((directory / "manifest.json").read_text())
assert report["status"] == "complete"
panel = directory / report["file"]
with panel.open("rb") as source:
    assert file_digest(source, "sha256").hexdigest() == report["panel_sha256"]

print(duckdb.execute("""
    SELECT date, ticker, close, return_20d, sector_relative_return
    FROM read_parquet(?)
    WHERE security_id = 'FB' AND date BETWEEN '2022-06-08' AND '2022-06-10'
    ORDER BY date
""", [str(panel)]).fetchall())
```

## Training universe

The initial build covers 2,514 trading sessions from January 4, 2016 through December 31, 2025. Each session has 100 distinct securities across 11 research groups. The 12 replacements bring the total to 112 security IDs and 251,400 unique security-date rows. The counts below determine the sample. They do not prescribe portfolio weights.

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

### Selection and data quality

The [roster and events](../backend/backtesting/universe.py) are fixed in code so rebuilding does not silently select a new universe. This is a historical large-cap research sample. It is neither a replication of an index nor a certified point-in-time security master.

1. **Formation.** Use the [October 2015 company snapshot](https://github.com/datasets/s-and-p-500-companies/blob/4d720b0c478ad98fed961d0e76449c7cd50faa15/data/constituents-financials.csv). Restrict to names in the index at the start of 2016 with reported market caps. Use the largest reported values in each group, retaining the snapshot's ranking limitations. There is no annual reranking. This favors established companies and excludes later entrants.
2. **Groups.** The snapshot used ten sectors. For the research groups, split real estate names out of financials and combine telecom with selected internet, media and entertainment companies (including GOOGL, FB, DIS, CMCSA, TWX, TWC, FOXA, NFLX and EA). Freeze groups at formation. These analyst-defined categories can differ from official classifications at any date. The builder also supports dated group changes.
3. **Exits.** Check [ticker intervals and changes](https://github.com/fja05680/sp500/tree/f4ded53582bf937f7c002fb0f27640603f8c841e) and select the next eligible name in the same formation group. Intervals include `start` and exclude `stop`. Two replacements begin at trading suspension before the index removal, [Time Warner on June 15, 2018](https://www.sec.gov/Archives/edgar/data/1105705/000095015718000694/form8-k.htm) and [Allergan on May 11, 2020](https://www.sec.gov/Archives/edgar/data/1578845/000119312520137717/d927229d8k.htm). The membership changes determine available observations only. Model merger consideration, delisting proceeds and open positions separately before scoring any exit.
4. **Identity.** `security_id` is the formation symbol within this panel. `ticker` is the trading symbol on that date. For example, FB and META share one history. The [archive adapter](../backend/backtesting/archive.py) maps formation IDs to provider series including retired identifiers such as `DD-201708`. These labels can change between releases. Verify mappings against the release membership intervals before adopting a new snapshot. Never use identifiers as numeric inputs.
5. **Prices.** The [archive](https://github.com/Johnbrick123/sp500-data) combines multiple sources. Multiply each OHLC price by `adj_close / close` to apply consistent split and dividend adjustments. Keep volume as supplied, which can have different split conventions by vendor. Exclude carried prices. The yfinance adapter instead requests `auto_adjust=True`. Do not credit dividends again.

The initial archive SHA-256 is `1d6b87a9bc4113627da7a09d871a84711986ba6119220187d44cf592dbc67629`. A 2016–2025 AAPL comparison with yfinance matched all 2,514 dates. The largest absolute difference in daily close returns was about 1.25 basis points. The archive also uses Yahoo data, so this checks consistency without establishing independent vendor agreement. Adjustment revisions, sector history and delisting terms remain research limitations.

## Panel columns

[Feature calculations](../backend/backtesting/features.py) use observations available through the row's close. Each row carries `date`, `security_id`, `ticker`, `sector`, adjusted `open`, `high`, `low`, `close` and `volume`.

| Column | Meaning |
| --- | --- |
| `return_1d`, `return_5d`, `return_20d` | Trailing close returns as decimal fractions |
| `range_fraction`, `relative_volume` | Daily range divided by close, and volume divided by the trailing 20-session mean |
| `volatility_20d`, `relative_volatility` | Sample standard deviation of 20 daily returns and its ratio to the day's cross-sectional median |
| `sector_relative_return`, `sector_peer_count` | Daily return minus the mean of other eligible group members and the number of valid peers |
| `breadth`, `market_count` | Fraction of available daily returns above zero and number of valid daily returns |
| `momentum_rank` | Percentile rank of the trailing 20-session return on that date |

Trailing windows reset on entry or after a gap. A rename preserves history. Sector comparisons require at least two other valid observations. Market comparisons require at least three valid observations. Insufficient history and undefined ratios remain null. The initial build has 249,160 rows with full 20-session return histories. No future labels, fitted transforms or model results are included. See the [walk-forward evaluation plan](ml-trading-strategy.md#walk-forward-evaluation) before training.
