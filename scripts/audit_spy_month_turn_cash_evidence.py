"""Bind SPY distribution and settlement dates to the proposed close windows."""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime
from io import BytesIO
from pathlib import Path

from audit_approved_distributions import ARCHIVE as DISTRIBUTION_ARCHIVE
from audit_approved_market_calendar import ARCHIVE as CALENDAR_ARCHIVE
from audit_approved_market_calendar import legacy_core, requests_for, settlement_rows
from audit_spy_distribution_notices import ARCHIVE as EARLIER_DISTRIBUTION_ARCHIVE
from audit_spy_distribution_notices import receipt
from audit_spy_historical_cutoffs import bound_json
from audit_spy_historical_settlement import ARCHIVE as EARLIER_CALENDAR_ARCHIVE
from audit_spy_month_turn_coverage import ARCHIVE as MONTH_TURN_ARCHIVE
from audit_spy_month_turn_coverage import month_turn_pairs
from audit_spy_month_turn_quote_clocks import COVERAGE_SHA256
from check_forward_coverage import DEFAULT_ROOT
from check_paper_market_calendar import read_receipt
from probe_sector_quote_clock import checked_path
from pypdf import PdfReader

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-month-turn-cash-evidence-v1")
DISTRIBUTION_SHA256 = "55d19fa13c9bdb51ed30ff131267cdfecf507731a33823dbd5faceaa88b11d03"
CALENDAR_SHA256 = "0c305dca4487a62fbe2ad37351836340adb87a7ffd6424f99215dff5ff673e51"
EARLIER_CALENDAR_SHA256 = "fb1efb13ae58ba03abd225805e4b998b45e96a1812e89a7a26e9c9834f5eb749"
EARLIER_DISTRIBUTION_SHA256 = "5715f5d27b8effbc3f27badc2d07bff733eb5a9edce4d0b4988f9430198603b8"
SCHEDULE_URL = (
    "https://www.ssga.com/library-content/products/fund-data/etfs/us/distribution/"
    "SPDR_Dividend_Distribution_Schedule.pdf"
)
ARMS = ("turn", "control")


def approved_settlements(archive, split, report, dates):
    if report["approved_dates_et"] != [dates["start"], dates["end"]]:
        raise ValueError("Settlement calendar scope differs from the month-turn dates")
    start, end = (date.fromisoformat(dates[key]) for key in ("start", "end"))
    maps = {}
    for version, (endpoint, request) in requests_for(start, end).items():
        metadata = report["core_calendar_evidence"][version]
        path = checked_path(archive / CALENDAR_ARCHIVE / split / f"{version}.json")
        payload, _, _, digest = read_receipt(path, endpoint, request)
        if digest != metadata["receipt_sha256"] or not metadata["agrees"]:
            raise ValueError("Settlement calendar differs from its checked endpoint receipt")
        maps[version] = settlement_rows(legacy_core(payload) if version == "v2" else payload)
    settlements = {}
    for trade_date in maps["v2"].keys() | maps["v3"].keys():
        first, second = (maps[key].get(trade_date) for key in ("v2", "v3"))
        settlements[trade_date.isoformat()] = (
            first.isoformat() if first is not None and first == second else None
        )
    return settlements


def approved_distributions(report, dates):
    if report["ex_date_bounds"] != [dates["start"], dates["end"]]:
        raise ValueError("Distribution scope differs from the month-turn dates")
    spy = report["funds"]["SPY"]
    matched = spy["matched_ex_dates"]
    if (
        spy["issuer_only_ex_dates"]
        or spy["vendor_only_ex_dates"]
        or not all(row["same_terms"] for row in matched)
    ):
        raise ValueError("Approved SPY cash distribution terms are unresolved")
    return {row["ex_date"]: row["issuer"]["payable_date"] for row in matched}


def in_position_on_ex_date(entry, exit_, ex_date):
    return entry < ex_date <= exit_


def settlement_status(settles, entry):
    if entry is None:
        return "no_next_entry_in_scope"
    if settles is None:
        return "settlement_date_unresolved"
    if settles == entry:
        return "same_date_cash_credit_time_unobserved"
    return "settles_before_entry_date" if settles < entry else "settles_after_entry_date"


def cash_evidence(pairs, distributions, settlements):
    included = [(day, pair) for day, pair in pairs.items() if pair["status"] == "within_scope"]
    counts = Counter()
    results = {}
    for index, (day, pair) in enumerate(included):
        following = included[index + 1][1] if index + 1 < len(included) else None
        arms = {}
        for arm in ARMS:
            entry, exit_ = (pair[arm][f"{key}_session_et"] for key in ("entry", "exit"))
            owned = [ex for ex in distributions if in_position_on_ex_date(entry, exit_, ex)]
            payable = [ex for ex, due in distributions.items() if entry <= due <= exit_]
            next_entry = following[arm]["entry_session_et"] if following is not None else None
            settles = settlements.get(exit_)
            state = settlement_status(settles, next_entry)
            counts[f"same_arm_{state}"] += 1
            if owned:
                counts["windows_with_distribution_entitlement"] += 1
            if payable:
                counts["windows_with_issuer_payment_date"] += 1
            arms[arm] = {
                "entry_session_et": entry,
                "exit_session_et": exit_,
                "distribution_ex_dates_held": owned,
                "distribution_payables_by_ex_date": {ex: distributions[ex] for ex in payable},
                "sale_settlement_date_et": settles,
                "next_same_arm_entry_et": next_entry,
                "same_arm_cash_status": state,
            }
        handoff = settlement_status(
            arms["turn"]["sale_settlement_date_et"], arms["control"]["entry_session_et"]
        )
        counts[f"cross_arm_{handoff}"] += 1
        results[day] = {**arms, "cross_arm_cash_status": handoff}
    return {
        "complete_calendar_pairs": len(included),
        "issuer_distributions_by_ex_date": distributions,
        "counts": dict(counts),
        "month_end_sessions": results,
    }


def schedule_terms(pages):
    pdf_date = r"\d{1,2}/\d{1,2}/\d{4}"
    pattern = re.compile(
        rf"(December|Potential Excise Distribution)\s+({pdf_date})\s+({pdf_date})\s+({pdf_date})"
    )
    matches = []
    for index, text in enumerate(pages, start=1):
        if "Calendar Year 2026" not in text or "(SPY)" not in text:
            continue
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        address = next(i for i, line in enumerate(lines) if "(SPY)" in line)
        headings = [i for i, line in enumerate(lines) if line.startswith("Ex Date")]
        start = max(i for i in headings if i < address)
        end = next((i for i in headings if i > address), len(lines))
        for line in lines[start + 1 : end]:
            match = pattern.fullmatch(line)
            if match:
                label, *dates = match.groups()
                ex, record, payable = (
                    datetime.strptime(raw, "%m/%d/%Y").date().isoformat() for raw in dates
                )
                if not "2026-12-01" <= ex <= "2026-12-31" or not ex <= record <= payable:
                    raise ValueError("Unexpected SPY December schedule dates")
                matches.append(
                    {
                        "page": index,
                        "status": "potential_excise"
                        if label.startswith("Potential")
                        else "scheduled",
                        "ex_date_et": ex,
                        "record_date": record,
                        "payable_date": payable,
                    }
                )
    if len(matches) != 2 or {row["status"] for row in matches} != {"scheduled", "potential_excise"}:
        raise ValueError("Expected SPY's regular and potential December distribution schedule rows")
    return matches


def forward_schedule(root, fetch):
    archive = checked_path(root / ARCHIVE / "2026-spy-distribution-schedule.json")
    body, source = receipt(archive, SCHEDULE_URL, fetch)
    pages = (page.extract_text(extraction_mode="layout") for page in PdfReader(BytesIO(body)).pages)
    terms = schedule_terms(pages)
    pair = month_turn_pairs("2026-12-01", "2027-01-31")["2026-12-31"]
    for term in terms:
        term["arms_holding_on_projected_ex_date"] = [
            arm
            for arm in ARMS
            if in_position_on_ex_date(
                pair[arm]["entry_session_et"], pair[arm]["exit_session_et"], term["ex_date_et"]
            )
        ]
    return {"issuer_schedule": source, "proposed_dates": pair, "issuer_schedule_rows": terms}


def audit(root, runtime, *, fetch_schedule=False):
    coverage = bound_json(root, MONTH_TURN_ARCHIVE / "coverage.json", COVERAGE_SHA256)
    calendar = bound_json(runtime, CALENDAR_ARCHIVE / "report.json", CALENDAR_SHA256)
    dividends = bound_json(runtime, DISTRIBUTION_ARCHIVE / "report.json", DISTRIBUTION_SHA256)
    if any(
        source["experiment_sha256"] != coverage["experiment_config_sha256"]
        for source in (calendar, dividends)
    ):
        raise ValueError("Approved cash sources use a different experiment configuration")

    approved = {}
    for split, span in coverage["approved_splits"].items():
        terms = approved_distributions(dividends["splits"][split], span["dates"])
        settlements = approved_settlements(runtime, split, calendar["splits"][split], span["dates"])
        approved[split] = cash_evidence(span["month_end_sessions"], terms, settlements)
    earlier_cal = bound_json(
        root, EARLIER_CALENDAR_ARCHIVE / "coverage.json", EARLIER_CALENDAR_SHA256
    )
    earlier_div = bound_json(
        root, EARLIER_DISTRIBUTION_ARCHIVE / "coverage.json", EARLIER_DISTRIBUTION_SHA256
    )
    earlier = cash_evidence(
        coverage["prior_auction_coverage"]["month_end_sessions"],
        {row["us_ex_date_et"]: row["us_payable_date"] for row in earlier_div["notices"]},
        {day: row["agreed_settlement_date_et"] for day, row in earlier_cal["sessions"].items()},
    )
    return {
        "scope": "spy_month_turn_distribution_and_settlement_date_evidence",
        "broker_cash_credit_times": "unobserved",
        "source_sha256": {
            "month_turn_coverage": COVERAGE_SHA256,
            "approved_settlement": CALENDAR_SHA256,
            "approved_distributions": DISTRIBUTION_SHA256,
            "earlier_settlement": EARLIER_CALENDAR_SHA256,
            "earlier_distributions": EARLIER_DISTRIBUTION_SHA256,
        },
        "approved_splits": approved,
        "earlier_archive": earlier,
        "december_2026_preflight": forward_schedule(root, fetch_schedule),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--runtime-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch-schedule", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(
            root, _check(args.runtime_root, collection=True), fetch_schedule=args.fetch_schedule
        )
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
