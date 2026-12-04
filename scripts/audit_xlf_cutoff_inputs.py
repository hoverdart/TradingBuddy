"""Replay the XLF source receipts against the same market cutoff."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import audit_xlf_futures_receipt as futures
import observe_xlf_equity_quotes as equity
import observe_xlf_fx_quote as fx
from audit_xlf_basket_sources import ARCHIVE as ISSUER_ARCHIVE
from audit_xlf_basket_sources import INCOMPLETE, read_source, safe_path, share_history
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-cutoff-inputs-v1")
UNOBSERVED = ("futures_quote", "futures_position", "money_market_nav", "cash_and_margin")


def fx_receipt(root, day, attempt, available_by):
    if attempt:
        return safe_path(root / fx.ARCHIVE / "preflight" / f"{attempt}.json")
    directory = safe_path(root / fx.ARCHIVE / day)
    paths = [
        path
        for path in directory.iterdir()
        if equity.ATTEMPT.fullmatch(path.stem)
        and datetime.strptime(path.stem, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC) <= available_by
    ]
    if not paths:
        raise FileNotFoundError("No scheduled FX receipt")
    if len(paths) != 1:
        raise ValueError("More than one scheduled FX response")
    return safe_path(paths[0])


def unavailable(error):
    return {
        "status": "missing" if isinstance(error, FileNotFoundError) else "unverifiable",
        "reason": str(error),
    }


def check_shares(issuer_root, cohort, preceding, cutoff, as_of):
    try:
        source = read_source(issuer_root / cohort.attempt / "nav.json", "nav", available_by=as_of)
        if source is None:
            raise FileNotFoundError("No NAV receipt available at audit time")
        raw, received, digest = source
        if received > cutoff:
            return {"status": "received_after_assessment", "received_at_utc": received.isoformat()}
        shares = share_history(raw).get(preceding)
    except INCOMPLETE as error:
        return unavailable(error)
    return {
        "status": "observed" if shares is not None else "preceding_session_shares_missing",
        "effective_date_et": preceding.isoformat(),
        "shares_outstanding": shares,
        "received_at_utc": received.isoformat(),
        "receipt_sha256": digest,
    }


def check_futures(root, session, cutoff, as_of, selection):
    requested = {
        "attempt": selection.attempt,
        "contract": selection.contract,
        "max_quote_age_microseconds": selection.max_quote_age // timedelta(microseconds=1),
    }
    try:
        observation = futures.read_stream(root, session, cutoff, as_of, selection)
        if observation is None:
            raise FileNotFoundError("No completed futures stream available at audit time")
    except (*INCOMPLETE, RuntimeError, OverflowError) as error:
        return {**requested, **unavailable(error)}
    status = "observed" if observation["status"] == "two_sided_by_cutoff" else observation["status"]
    return {**requested, "status": status, "evidence": observation}


def audit(root, session, as_of, *, preflight=None, futures_stream=None):
    as_of = utc(as_of)
    if preflight is not None and (
        len(preflight) != 2 or not all(equity.ATTEMPT.fullmatch(part) for part in preflight)
    ):
        raise ValueError("Expected UTC attempt names for the two preflight archives")
    if preflight and futures_stream is not None:
        raise ValueError("A futures stream belongs to the scheduled cutoff audit")
    cutoff = fx.cutoff_for(session)
    day = session.isoformat()
    report = {
        "scope": "xlf_basket_source_coverage_only",
        "mode": "preflight" if preflight else "cutoff",
        "session_date_et": day,
        "cutoff_utc": cutoff.isoformat(),
        "audit_started_at_utc": as_of.isoformat(),
    }
    if preflight is None and as_of < cutoff:
        return {**report, "status": "pending", "inputs": {}}

    visible_by = as_of if preflight else cutoff
    preceding = equity.preceding_session(session)
    issuer_root = safe_path(root / ISSUER_ARCHIVE / day)
    equity_root = safe_path(root / equity.ARCHIVE / day)
    capture_cutoff = None if preflight else cutoff
    stock_attempt, fx_attempt = preflight or (None, None)
    inputs = {}

    stock_path = (
        equity_root / "preflight" / f"{stock_attempt}.json"
        if stock_attempt
        else equity_root / "capture.json"
    )
    try:
        stock_receipt = equity.replay_capture(
            stock_path, issuer_root, session, capture_cutoff, available_by=as_of
        )
        if stock_receipt is None:
            raise FileNotFoundError("No IEX quote receipt available at audit time")
        cohort, stock_report = stock_receipt
    except INCOMPLETE as error:
        inputs["equity_quotes"] = unavailable(error)
        cohort = None
    else:
        if stock_report["coverage"] is None:
            status = "response_unusable"
        elif preflight:
            status = "preflight_only"
        else:
            status = (
                "observed" if stock_report["all_equities_qualified_at_cutoff"] else "incomplete"
            )
        inputs["equity_quotes"] = {"status": status, "evidence": stock_report}

    try:
        cohort = cohort or equity.latest_issuer_cohort(
            issuer_root, visible_by, effective_through=preceding
        )
    except INCOMPLETE as error:
        inputs["holdings"] = unavailable(error)
        inputs["shares_outstanding"] = {"status": "issuer_attempt_unavailable"}
    else:
        inputs["holdings"] = {
            "status": "observed" if cohort.effective == preceding else "holdings_date_mismatch",
            "attempt": cohort.attempt,
            "effective_date_et": cohort.effective.isoformat(),
            "received_at_utc": cohort.received.isoformat(),
            "receipt_sha256": cohort.digest,
        }
        inputs["shares_outstanding"] = check_shares(
            issuer_root, cohort, preceding, visible_by, as_of
        )

    try:
        fx_report = fx.verify_archive(
            fx_receipt(root, day, fx_attempt, as_of), capture_cutoff, available_by=as_of
        )
        if fx_report is None:
            raise FileNotFoundError("No FX receipt available at audit time")
    except INCOMPLETE as error:
        inputs["fx_quote"] = unavailable(error)
    else:
        status = "observed" if fx_report["status"] == "two_sided_by_cutoff" else fx_report["status"]
        inputs["fx_quote"] = {"status": status, "evidence": fx_report}

    inputs.update({kind: {"status": "unobserved"} for kind in UNOBSERVED})
    if futures_stream is not None:
        inputs["futures_quote"] = check_futures(root, session, cutoff, as_of, futures_stream)
    blockers = {
        name: item["status"] for name, item in inputs.items() if item["status"] != "observed"
    }
    return {
        **report,
        "status": "assessed",
        "preceding_session_date_et": preceding.isoformat(),
        "inputs": inputs,
        "blockers": blockers,
        "full_basket_ready": not blockers,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--preflight", nargs=2, metavar=("EQUITY_ATTEMPT", "FX_ATTEMPT"))
    parser.add_argument(
        "--futures-stream", nargs=3, metavar=("ATTEMPT", "CONTRACT", "MAX_QUOTE_AGE_MS")
    )
    args = parser.parse_args()
    now = datetime.now(UTC)
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        selection = None
        if args.futures_stream is not None:
            attempt, contract, max_age = args.futures_stream
            selection = futures.StreamSelection(
                attempt, contract, timedelta(milliseconds=int(max_age))
            )
        result = audit(root, args.session, now, preflight=args.preflight, futures_stream=selection)
        if result["status"] == "assessed":
            filename = f"{now:%Y%m%dT%H%M%S%fZ}-{result['mode']}.json"
            path = safe_path(root / ARCHIVE / args.session.isoformat() / filename)
            available = datetime.now(UTC)
            if available < now:
                raise ValueError("Local clock regressed during the XLF input audit")
            result = {**result, "available_at_utc": available.isoformat()}
            publish(path, result)
            result = {**result, "receipt": str(path.relative_to(root))}
    except (*INCOMPLETE, OverflowError) as error:
        parser.error(str(error))
    print(
        json.dumps({key: value for key, value in result.items() if key != "inputs"}, sort_keys=True)
    )


if __name__ == "__main__":
    main()
