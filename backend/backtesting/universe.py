"""Frozen 2015 research groups with dated replacements. See docs/data-sources.md."""

from dataclasses import dataclass, replace
from datetime import date

START = date(2016, 1, 1)
STOP = date(2026, 1, 1)  # Exclusive for every membership interval.


@dataclass(frozen=True)
class Membership:
    security_id: str  # Formation ticker, even after a rename
    ticker: str       # Symbol in use during this interval
    sector: str
    start: date = START
    stop: date = STOP


# Each position is held by one security at a time. Replacements below inherit
# the group of the departing stock. No price availability enters the selection.
INITIAL = {
    "Information Technology": "AAPL MSFT V ORCL IBM INTC CSCO MA QCOM ACN TXN HPQ",
    "Financials": "WFC JPM BAC C GS AXP AIG USB MS MET BLK PNC",
    "Health Care": "JNJ PFE GILD MRK UNH AGN AMGN BMY MDT ABBV LLY CELG",
    "Consumer Discretionary": "AMZN HD NKE MCD SBUX PCLN LOW F TGT TJX",
    "Industrials": "GE BA UPS MMM UTX HON UNP LMT DHR GD",
    "Communication Services": "GOOGL FB T VZ DIS CMCSA TWX TWC",
    "Consumer Staples": "WMT PG KO PEP PM CVS MO WBA",
    "Energy": "XOM CVX SLB KMI COP OXY PSX EOG",
    "Utilities": "DUK NEE D SO AEP EXC PCG",
    "Real Estate": "SPG AMT PSA EQR CCI HCN GGP",
    "Materials": "DOW DD MON LYB ECL PX",
}

# Effective date, departing symbol, incoming symbol. Keep the same ID only
# for a continuing series. In particular, the new FOXA, DD and DOW are distinct.
REPLACEMENTS = {
    "2016-05-18": [("TWC", "FOXA")],
    "2017-09-01": [("DOW", "APD"), ("DD", "PPG")],
    "2018-06-07": [("MON", "SHW")],
    "2018-06-15": [("TWX", "NFLX")],  # Trading suspended before index removal.
    "2018-08-28": [("GGP", "AVB")],
    "2018-10-31": [("PX", "IP")],
    "2019-01-18": [("PCG", "SRE")],
    "2019-03-20": [("TFCFA", "EA")],
    "2019-11-21": [("CELG", "BIIB")],
    "2020-05-11": [("AGN", "ABT")],   # Trading suspended before index removal.
    "2025-08-28": [("WBA", "MDLZ")],
}
RENAMES = {
    "2018-02-27": ("PCLN", "BKNG"),
    "2018-02-28": ("HCN", "WELL"),
    "2019-03-19": ("FOXA", "TFCFA"),
    "2020-04-03": ("UTX", "RTX"),
    "2022-06-09": ("FB", "META"),
}


def research_universe() -> list[Membership]:
    active = {
        ticker: Membership(ticker, ticker, sector)
        for sector, tickers in INITIAL.items() for ticker in tickers.split()
    }
    intervals = []
    for day in sorted(REPLACEMENTS.keys() | RENAMES.keys()):
        effective = date.fromisoformat(day)
        changes = REPLACEMENTS.get(day, [])
        if day in RENAMES:
            changes = [*changes, RENAMES[day]]
        for old, new in changes:
            previous = active.pop(old)
            intervals.append(replace(previous, stop=effective))
            security_id = previous.security_id if RENAMES.get(day) == (old, new) else new
            active[new] = Membership(security_id, new, previous.sector, effective)
    return [*intervals, *active.values()]
