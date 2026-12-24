import json
from collections import Counter
from contextlib import nullcontext
from datetime import date, timedelta

import duckdb
import httpx
import pandas as pd
import pytest
from pydantic import TypeAdapter

from backtesting.archive import ArchiveProvider, download_archive
from backtesting.data_loader import DailyBar, HistoricalDataLoader, ProviderUnavailable
from backtesting.dataset import build_dataset
from backtesting.features import close_features
from backtesting.universe import Membership, START, STOP, research_universe
from stock_quotes import StockSymbol

FRI = date(2024, 1, 12)
TUE = date(2024, 1, 16)  # Monday was an exchange holiday.
WED = date(2024, 1, 17)
THU = date(2024, 1, 18)


class Feed:
    name = "synthetic"

    def __init__(self):
        self.calls = []
        self.fail = set()
        self.days = (FRI, TUE, WED)

    def fetch(self, ticker, start, end):
        self.calls.append(ticker)
        if ticker in self.fail:
            raise ProviderUnavailable(ticker)
        return [
            DailyBar(date=day, open=100, high=120, low=90, close=100+i, volume=5)
            for i, day in enumerate(self.days) if start <= day <= end
        ]


def test_historical_validation_is_independent_of_dashboard(tmp_path):
    feed = Feed()
    loader = HistoricalDataLoader(feed, tmp_path)
    for ticker in ("JPM", "BRK-B"):
        assert loader.load(ticker, FRI, TUE).request.ticker == ticker
        with pytest.raises(ValueError):
            TypeAdapter(StockSymbol).validate_python(ticker)
    for ticker in ("../JPM", "A/B", "aapl", "", "AB CD", "JPM\n"):
        with pytest.raises(ValueError):
            loader.load(ticker, FRI, TUE)
    assert feed.calls == ["JPM", "BRK-B"]


def test_sector_targets_and_identity_at_every_change():
    members = research_universe()
    counts = {
        "Information Technology": 12, "Financials": 12, "Health Care": 12,
        "Industrials": 10, "Consumer Discretionary": 10, "Energy": 8,
        "Communication Services": 8, "Consumer Staples": 8, "Utilities": 7,
        "Real Estate": 7, "Materials": 6,
    }
    assert min(m.start for m in members) == START
    assert max(m.stop for m in members) == STOP
    for day in {d for m in members for d in (m.start, m.stop) if d < STOP}:
        active = [m for m in members if m.start <= day < m.stop]
        assert len({m.security_id for m in active}) == len({m.ticker for m in active}) == 100
        assert Counter(m.sector for m in active) == counts
    assert {m.ticker for m in members if m.security_id == "FB"} == {"FB", "META"}
    assert len({m.security_id for m in members}) == 112


def test_retry_resume_and_dated_membership(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr("backtesting.dataset.time.sleep", waits.append)
    members = [
        Membership("ABC", "ABC", "Tech", FRI, TUE),
        Membership("ABC", "XYZ", "Media", TUE, THU),
        Membership("DEF", "DEF", "Media", TUE, THU),
    ]
    feed = Feed()
    feed.fail.add("DEF")
    output = tmp_path / "result"
    cache = tmp_path / "cache"
    report = build_dataset(HistoricalDataLoader(feed, cache), members, output)
    assert report["status"] == "incomplete"
    assert not (output / "panel.parquet").exists()
    assert json.loads((output / "manifest.json").read_text())["failures"] == 1
    assert waits == [1, 2]
    assert feed.calls == ["ABC", "ABC", "DEF", "DEF", "DEF"]

    retry = Feed()
    report = build_dataset(HistoricalDataLoader(retry, cache), members, output)
    assert retry.calls == ["DEF"]
    assert report["status"] == "complete"
    assert report["rows"] == 5
    panel = duckdb.read_parquet(str(output / "panel.parquet")).project(
        "date, security_id, ticker, sector, return_1d"
    ).order("date, security_id").fetchall()
    assert [row[:4] for row in panel] == [
        (FRI, "ABC", "ABC", "Tech"),
        (TUE, "ABC", "XYZ", "Media"), (TUE, "DEF", "DEF", "Media"),
        (WED, "ABC", "XYZ", "Media"), (WED, "DEF", "DEF", "Media"),
    ]
    assert panel[1][4] == pytest.approx(0.01)
    assert panel[2][4] is None  # New entrants have no prior close.


def test_calendar_checks_cache_gaps_and_rejects_unexpected_dates(tmp_path):
    feed = Feed()
    loader = HistoricalDataLoader(feed, tmp_path / "cache")
    members = [Membership("JPM", "JPM", "Banks", FRI, THU)]
    feed.days = (FRI, FRI + timedelta(days=1), WED)
    loader.load("JPM", FRI, WED)  # An existing snapshot without calendar validation.
    report = build_dataset(loader, members, tmp_path)
    assert report["intervals"][0]["missing"] == [TUE]
    assert report["intervals"][0]["unexpected"] == [FRI + timedelta(days=1)]
    assert feed.calls == ["JPM", "JPM"]
    feed.days = (FRI, TUE, WED)
    assert build_dataset(loader, members, tmp_path)["rows"] == 3
    assert feed.calls == ["JPM"] * 3


@pytest.mark.parametrize("other", [
    Membership("A", "B", "Tech", FRI, WED),
    Membership("B", "A", "Tech", FRI, TUE),
])
def test_reject_overlapping_securities_or_tickers(other, tmp_path):
    with pytest.raises(ValueError, match="Overlapping"):
        build_dataset(HistoricalDataLoader(Feed()), [Membership("A", "A", "Tech", FRI, THU), other], tmp_path)


def test_archive_download_renamed_symbol_and_adjustments(tmp_path, monkeypatch):
    source = tmp_path / "snapshot.parquet"
    duckdb.sql("""
        SELECT * FROM (VALUES
            (DATE '2024-01-12','META',100,120,90,110,55,10,'yahoo'),
            (DATE '2024-01-12','FB',500,520,490,510,510,50,'yahoo'),
            (DATE '2024-01-16','META',110,110,110,110,55,0,'carried-patch')
        ) as prices(date,ticker,open,high,low,close,adj_close,volume,source)
    """).write_parquet(str(source))
    path = tmp_path / "prices.parquet"
    calls = []

    def stream(method, url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise httpx.ReadTimeout("retry")
        return nullcontext(httpx.Response(200, content=source.read_bytes(), request=httpx.Request(method, url)))

    monkeypatch.setattr(httpx, "stream", stream)
    monkeypatch.setattr("backtesting.archive.time.sleep", lambda _: None)
    download_archive(path)
    download_archive(path)
    assert len(calls) == 2
    provider = ArchiveProvider(path)
    assert provider.fetch("FB", FRI, TUE) == [
        DailyBar(date=FRI, open=50, high=60, low=45, close=55, volume=10)
    ]
    path.write_bytes(b"different revision")
    assert ArchiveProvider(path).name != provider.name


def test_peer_features_are_causal_and_gap_aware():
    days = list(pd.bdate_range("2024-02-01", periods=25).date)
    bars = pd.DataFrame([
        dict(date=day, security_id=t, ticker=t, sector="A" if t != "D" else "B",
             close=100+i*j, high=220, low=90, volume=5)
        for i, day in enumerate(days) for j, t in enumerate("ABCD", start=1)
        if not (t == "D" and i == 2)
    ])
    features = close_features(bars, days)
    second = features[features.date == days[1]].set_index("ticker")
    assert second.loc["A", "sector_relative_return"] == pytest.approx(0.01 - 0.025)
    assert second.loc["A", "breadth"] == 1
    assert pd.isna(second.loc["D", "sector_relative_return"])
    after_gap = features[(features.ticker == "D") & (features.date == days[3])]
    assert after_gap.return_1d.isna().all()
    assert features.iloc[-1].momentum_rank == 1
    bars.loc[(bars.date == days[-1]) & (bars.ticker == "A"), "close"] = 215
    changed = close_features(bars, days)
    pd.testing.assert_frame_equal(features[features.date < days[-1]], changed[changed.date < days[-1]])
    assert changed.iloc[-1].momentum_rank != features.iloc[-1].momentum_rank
