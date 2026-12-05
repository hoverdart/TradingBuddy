"""Review the fixed SPY month-turn receipts together at one audit cutoff."""

import argparse
import json
from pathlib import Path

import observe_spy_month_turn_distribution as sponsor
import observe_spy_month_turn_market as market
import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check


def compare_quote_clocks(broker, freeze):
    statuses = (broker["status"], freeze["status"])
    if "pending" in statuses:
        return {"status": "pending"}
    if statuses != ("two_sided_before_reference",) * 2:
        return {"status": "quote_pair_unavailable"}
    event_gap = (
        pd.Timestamp(freeze["quote_event_utc"]) - pd.Timestamp(broker["quote_event_utc"])
    ).value
    if event_gap < 0:
        return {"status": "quote_event_regressed", "event_gap_ns": event_gap}
    if event_gap == 0 and freeze["book"] != broker["book"]:
        return {"status": "conflicting_books_at_same_event", "event_gap_ns": 0}
    return {"status": "same_event" if event_gap == 0 else "later_event", "event_gap_ns": event_gap}


def summarize_window(endpoints):
    pending, unavailable, without_unique_trade = [], [], []
    for endpoint in endpoints:
        role = endpoint["role"]
        for key, expected in (
            ("preclose_iex", "two_sided_before_reference"),
            ("pre_freeze_iex", "two_sided_before_reference"),
            ("closing_sip", "complete_response"),
        ):
            receipt = endpoint[key]
            if receipt["status"] == "pending":
                pending.append(f"{role}:{key}")
            elif receipt["status"] != expected:
                unavailable.append(f"{role}:{key}")
        auction = endpoint["closing_sip"]
        if (
            auction["status"] == "complete_response"
            and auction["arca_close_mark_comparison"]["closing_trade"]["status"] != "unique"
        ):
            without_unique_trade.append(role)
    return {
        "pending_market_checks": pending,
        "unavailable_market_checks": unavailable,
        "complete_auction_checks_without_unique_arca_trade": without_unique_trade,
    }


def audit(root, as_of):
    archive = market.audit(root, as_of)
    if archive["cash_evidence_sha256"] != sponsor.RESEARCH_SHA256:
        raise ValueError("Market and sponsor recorders bind different cash research")
    windows = {"turn": [], "control": []}
    for session, role in market.DATES.items():
        checks = {kind: archive["slots"][f"{session}:{kind}"] for kind in market.KINDS}
        comparison = compare_quote_clocks(checks["preclose_iex"], checks["pre_freeze_iex"])
        windows[role.split("_", 1)[0]].append(
            {
                "session_date_et": session.isoformat(),
                "role": role,
                "quote_clock_comparison": comparison,
                **checks,
            }
        )
    turn_entry_quote = windows["turn"][0]["preclose_iex"]
    if (
        turn_entry_quote["session_date_et"] != sponsor.SESSION.isoformat()
        or stamp(turn_entry_quote["broker_reference_utc"]) != sponsor.CUTOFF
    ):
        raise ValueError("Turn-entry quote and sponsor reference clocks disagree")
    try:
        distribution = sponsor.audit(root, as_of)
    except market.UNREADABLE as error:
        distribution = {"status_at_reference": "unverifiable", "reason": str(error)}
    return {
        "scope": "spy_month_turn_forward_market_and_sponsor_evidence",
        "as_of_utc": as_of.isoformat(),
        "cash_evidence_sha256": archive["cash_evidence_sha256"],
        "windows": {
            name: {"endpoints": endpoints, **summarize_window(endpoints)}
            for name, endpoints in windows.items()
        },
        "turn_entry_sponsor": distribution,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and args.as_of > now:
        parser.error("--as-of requires a current or earlier clock")
    try:
        report = audit(_check(args.root, collection=True), args.as_of or now)
    except market.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
