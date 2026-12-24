"""Read a local sp500-data release, including companies absent from live feeds."""

import time
from datetime import date
from hashlib import file_digest
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import httpx

from backtesting.data_loader import DailyBar, ProviderUnavailable

ARCHIVE_URL = "https://github.com/Johnbrick123/sp500-data/releases/download/data/prices.parquet"

# Archive series labels differ from the formation ticker for retired symbols,
# spinoffs and renames. Never substitute today's DD, DOW, FOXA or FB series.
ARCHIVE_LABELS = {
    "DD": "DD-201708", "DOW": "DOW-201708", "FOXA": "FOXA-201903",
    "GGP": "GGP-201808", "MON": "MON-201806", "TWC": "TWC-201605",
    "TWX": "TWX-201806", "PCLN": "BKNG", "FB": "META", "HCN": "WELL",
    "UTX": "RTX", "PX": "LIN", "EQR": "VMRK",
}


def download_archive(path: Path) -> None:
    """Download once. Never replace a local release or append to a different one."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "prices.parquet"
        for attempt in range(3):
            try:
                with httpx.stream("GET", ARCHIVE_URL, follow_redirects=True, timeout=60) as response:
                    response.raise_for_status()
                    with staged.open("wb") as output:
                        for chunk in response.iter_bytes():
                            output.write(chunk)
                break
            except httpx.HTTPError as error:
                if isinstance(error, httpx.HTTPStatusError):
                    if error.response.status_code < 500 and error.response.status_code not in (408, 429):
                        raise
                if attempt == 2:
                    raise ProviderUnavailable("Could not download the price archive") from error
                time.sleep(2 ** attempt)
        duckdb.execute("""
            SELECT date, ticker, open, high, low, close, adj_close, volume, source
            FROM read_parquet(?) LIMIT 1
        """, [str(staged)])
        staged.replace(path)


class ArchiveProvider:
    """The ticker argument is the formation ID in this specific universe."""

    def __init__(self, path: Path):
        self.path = path
        with path.open("rb") as source:
            self.sha256 = file_digest(source, "sha256").hexdigest()
        # Never reuse a snapshot from another release or adjustment convention.
        self.name = f"sp500_v2_{self.sha256}"

    def fetch(self, ticker: str, start: date | None, end: date) -> list[DailyBar]:
        label = ARCHIVE_LABELS.get(ticker, ticker)
        rows = duckdb.execute("""
            SELECT date::DATE, open, high, low, close, adj_close, volume
            FROM read_parquet(?)
            WHERE ticker = ? AND date BETWEEN ? AND ?
              AND source <> 'carried-patch'
            ORDER BY date
        """, [str(self.path), label, start or date.min, end]).fetchall()
        bars = []
        for day, opening, high, low, close, adjusted, volume in rows:
            if any(v is None or not isfinite(v) or v <= 0 for v in (opening, high, low, close, adjusted)):
                raise ValueError(f"Missing or invalid price for {label} on {day}")
            if volume is None or not float(volume).is_integer():
                raise ValueError(f"Missing or fractional volume for {label} on {day}")
            # Use the same adjustment for all four prices. Keep reported volume.
            factor = adjusted / close
            bars.append(DailyBar(
                date=day, open=opening * factor, high=high * factor, low=low * factor,
                close=close * factor, volume=int(volume),
            ))
        return bars
