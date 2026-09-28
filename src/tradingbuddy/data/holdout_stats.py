"""Only narrow aggregate coverage/missing-minute/spread access to holdout.

No general loader, arbitrary projections, callbacks, or market-data return values.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from tradingbuddy.data.validate import coverage


def coverage_statistics(path: Path, start: str, end: str) -> dict:
    root = path.resolve()
    if "holdout" not in root.parts or not root.is_file() or root.suffix != ".parquet":
        raise ValueError("A holdout Parquet file is required")
    frame = pd.read_parquet(root, columns=["event_time", "symbol", "feed", "adjustment"])
    return coverage(frame, start, end)


def spread_statistics(path: Path) -> dict:
    root = path.resolve()
    if "holdout" not in root.parts or not root.is_file() or root.suffix != ".parquet":
        raise ValueError("A holdout Parquet file is required")
    frame = pd.read_parquet(root, columns=["bid", "ask", "feed", "symbol", "adjustment"])
    from tradingbuddy.data.validate import single_series

    single_series(frame)
    valid = frame[
        (frame.bid > 0)
        & (frame.ask > 0)
        & (frame.bid <= frame.ask)
        & np.isfinite(frame.bid)
        & np.isfinite(frame.ask)
    ]
    spreads = 10000 * (valid.ask - valid.bid) / ((valid.ask + valid.bid) / 2)
    median = spreads.median()
    return {
        "valid_quotes": len(valid),
        "median_spread_bps": None if pd.isna(median) else float(median),
    }
