"""Close-of-session features. No forward targets or fitted transformations."""

from datetime import date

import pandas as pd


def close_features(bars: pd.DataFrame, sessions: list[date], min_peers: int = 2) -> pd.DataFrame:
    """Compute trailing features within continuous histories, then compare peers."""
    if min_peers < 1:
        raise ValueError("min_peers must be positive")
    if bars.duplicated(["security_id", "date"]).any():
        raise ValueError("Duplicate security and trading date")
    frame = bars.sort_values(["security_id", "date"]).reset_index(drop=True)
    session_number = frame.date.map({day: i for i, day in enumerate(sessions)})
    if session_number.isna().any():
        raise ValueError("Bar outside trading calendar")

    # A new holding, re-entry after a gap or missing session resets the lookback.
    # Symbol and sector changes alone do not erase the company's history.
    segment = (frame.security_id.ne(frame.security_id.shift()) | session_number.diff().ne(1)).cumsum()
    prices = frame.close.groupby(segment)
    features = frame[["date", "security_id", "ticker", "sector"]].copy()
    for horizon in (1, 5, 20):
        features[f"return_{horizon}d"] = frame.close / prices.shift(horizon) - 1
    features["range_fraction"] = (frame.high - frame.low) / frame.close
    avg_volume = frame.volume.groupby(segment).transform(lambda v: v.rolling(20).mean())
    features["relative_volume"] = frame.volume / avg_volume.where(avg_volume > 0)
    features["volatility_20d"] = features.return_1d.groupby(segment).transform(
        lambda r: r.rolling(20).std()
    )

    returns = features.return_1d
    sector = returns.groupby([frame.date, frame.sector])
    peers = sector.transform("count") - returns.notna().astype(int)
    features["sector_peer_count"] = peers
    peer_mean = (sector.transform("sum") - returns) / peers.where(peers >= min_peers)
    features["sector_relative_return"] = returns - peer_mean

    daily_count = returns.groupby(frame.date).transform("count")
    features["market_count"] = daily_count
    positive = returns.gt(0).groupby(frame.date).transform("sum")
    features["breadth"] = positive / daily_count.where(daily_count > min_peers)
    momentum = features.return_20d.groupby(frame.date)
    features["momentum_rank"] = momentum.rank(pct=True).where(momentum.transform("count") > min_peers)
    volatility = features.volatility_20d.groupby(frame.date)
    median = volatility.transform("median")
    features["relative_volatility"] = features.volatility_20d / median.where(
        (median > 0) & (volatility.transform("count") > min_peers)
    )
    return features.sort_values(["date", "security_id"]).reset_index(drop=True)
