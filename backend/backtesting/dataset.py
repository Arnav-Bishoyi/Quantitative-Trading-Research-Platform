"""Build the offline research panel with python -m backtesting.dataset."""

import argparse
import json
import time
from dataclasses import asdict
from datetime import date, datetime, timedelta
from hashlib import file_digest
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import duckdb
import exchange_calendars as xcals
import pandas as pd

from backtesting.archive import ARCHIVE_LABELS, ARCHIVE_URL, ArchiveProvider, download_archive
from backtesting.data_loader import (
    HistoricalData, HistoricalDataLoader, ProviderUnavailable, SessionMismatch,
)
from backtesting.features import close_features
from backtesting.universe import Membership, research_universe


def _calendar(members: list[Membership]) -> list[date]:
    if not members or any(m.start >= m.stop for m in members):
        raise ValueError("Expected nonempty membership intervals")
    for key in ("security_id", "ticker"):
        ordered = sorted(members, key=lambda m: (getattr(m, key), m.start))
        for a, b in pairwise(ordered):
            if getattr(a, key) == getattr(b, key) and b.start < a.stop:
                raise ValueError(f"Overlapping {key} intervals for {a.ticker}")
    first = min(m.start for m in members)
    last = max(m.stop for m in members) - timedelta(days=1)
    if last >= datetime.now(ZoneInfo("America/New_York")).date():
        raise ValueError("Training data must end before today in New York")
    # Pad for requests whose endpoints fall on weekends or holidays.
    week = timedelta(days=7)
    calendar = xcals.get_calendar("XNYS", start=first - week, end=last + week)
    return list(calendar.sessions_in_range(first, last).date)


def _load_interval(
    loader: HistoricalDataLoader, member: Membership, expected: set[date],
) -> HistoricalData:
    for attempt in range(3):
        try:
            return loader.load(
                member.security_id, member.start, member.stop - timedelta(days=1),
                expected_dates=expected,
            )
        except ProviderUnavailable:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def build_dataset(
    loader: HistoricalDataLoader, members: list[Membership], output_dir: Path,
) -> dict:
    """Checkpoint each interval. Only publish a panel once all intervals pass."""
    sessions = _calendar(members)
    if not sessions:
        raise ValueError("No exchange sessions in the requested period")
    report = {
        "status": "building", "provider": loader.provider.name,
        "calendar": "XNYS", "auto_adjust": True,
        "sessions": len(sessions), "intervals": [], "failures": 0,
    }
    if isinstance(loader.provider, ArchiveProvider):
        report["archive_url"] = ARCHIVE_URL
        report["archive_sha256"] = loader.provider.sha256
        report["archive_labels"] = ARCHIVE_LABELS

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = output_dir / "manifest.json"

    def checkpoint():
        temp = manifest.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2, default=str) + "\n")
        temp.replace(manifest)

    checkpoint()
    frames = []
    for member in members:
        expected = {day for day in sessions if member.start <= day < member.stop}
        entry = {**asdict(member), "expected": len(expected)}
        report["intervals"].append(entry)
        if not expected:
            entry["status"] = "closed"
        else:
            try:
                history = _load_interval(loader, member, expected)
            except (ProviderUnavailable, ValueError, duckdb.Error) as error:
                entry.update(status="failed", error=str(error))
                if isinstance(error, SessionMismatch):
                    entry.update(missing=error.missing, unexpected=error.unexpected)
                report["failures"] += 1
            else:
                bars = pd.DataFrame([bar.model_dump() for bar in history.sessions])
                frames.append(bars.assign(
                    security_id=member.security_id, ticker=member.ticker, sector=member.sector,
                ))
                entry.update(status="ok", rows=len(bars), first=bars.date.min(), last=bars.date.max())
        checkpoint()

    if not frames and not report["failures"]:
        raise ValueError("No trading sessions during membership")
    if report["failures"]:
        report["status"] = "incomplete"
        checkpoint()
        return report

    bars = pd.concat(frames, ignore_index=True)
    features = close_features(bars, sessions)
    panel = features.merge(bars, on=["date", "security_id", "ticker", "sector"], validate="1:1")
    panel = panel.sort_values(["date", "security_id"])
    path = output_dir / "panel.parquet"
    with TemporaryDirectory(dir=output_dir) as tmp:
        staged = Path(tmp) / path.name
        duckdb.from_df(panel).write_parquet(str(staged), compression="zstd")
        with staged.open("rb") as source:
            report["panel_sha256"] = file_digest(source, "sha256").hexdigest()
        staged.replace(path)
    report.update(
        status="complete", file=path.name, rows=len(panel),
        securities=panel.security_id.nunique(), sectors=panel.sector.nunique(),
        complete_feature_rows=len(features.dropna()),
    )
    checkpoint()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=Path("data/sources/prices.parquet"))
    parser.add_argument("--output", type=Path, default=Path("data/training"))
    parser.add_argument("--download", action="store_true", help="Download the archive if absent")
    args = parser.parse_args()
    if args.download:
        download_archive(args.archive)
    if not args.archive.is_file():
        parser.error(f"Missing {args.archive}. Pass --download or provide a local --archive.")
    loader = HistoricalDataLoader(provider=ArchiveProvider(args.archive))
    report = build_dataset(loader, research_universe(), args.output)
    if report["failures"]:
        raise SystemExit(f"{report['failures']} failed intervals. See {args.output / 'manifest.json'}")
    print(f"{report['rows']:,} rows over {report['sessions']:,} sessions in {args.output / 'panel.parquet'}")


if __name__ == "__main__":
    main()
