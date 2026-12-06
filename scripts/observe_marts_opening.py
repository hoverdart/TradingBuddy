"""Collect December Census release-day XLY and SPY opening input coverage on IEX."""

import argparse
import json
from datetime import timedelta
from pathlib import Path
from tempfile import mkdtemp

import observe_eia_release_quotes as market
import observe_iex_market_window as windows
from check_forward_coverage import DEFAULT_ROOT
from observe_marts_release import ARCHIVE, RELEASE
from opening_receipt_publication import checked
from probe_alpaca_stream import RESEARCH_MINUTES
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

SYMBOLS = ("XLY", "SPY")
SESSION = RELEASE.date()
MINUTE = timedelta(minutes=1)


def plan():
    (session,) = schedule(str(SESSION), str(SESSION)).itertuples()
    start = session.open.to_pydatetime()
    end = start + RESEARCH_MINUTES * MINUTE
    if end + market.BAR_GRACE >= stamp(market.plan()[SESSION]["launch_utc"]):
        raise ValueError("The retail opening capture would overlap the EIA IEX collector")
    return {
        "session_date_et": SESSION.isoformat(),
        "launch_utc": (start - MINUTE).isoformat(),
        "mark_utc": start.isoformat(),
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "capture_deadline_utc": (end + market.BAR_GRACE).isoformat(),
        "symbols": list(SYMBOLS),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    if args.as_of is not None and args.mode != "status":
        parser.error("--as-of applies to status only")
    try:
        slot = plan()
        root = checked(_check(args.root, collection=True) / ARCHIVE / "opening-iex")
        attempt = checked(root / "scheduled" / str(SESSION))
        if args.mode == "plan":
            report = slot
        elif args.mode == "preflight":
            parent = checked(root / "preflight")
            parent.mkdir(parents=True, exist_ok=True)
            folder = Path(mkdtemp(dir=parent))
            report = {
                **windows.capture(folder / "capture", slot, preflight=True),
                "archive": folder.name,
            }
        elif args.mode == "run-due":
            report = windows.run_due(attempt, slot, now_utc())
        else:
            report, _ = windows.read_observation(attempt, slot, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "subscription_acknowledged")
    except (IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
