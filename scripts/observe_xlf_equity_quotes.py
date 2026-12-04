"""Archive one timed IEX response for the equities in a retained XLF holdings file."""

import argparse
import base64
import json
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

import requests
from audit_xlf_basket_quotes import ISSUER_ARCHIVE, LOOKBACK, equity_tickers
from audit_xlf_basket_sources import INCOMPLETE, holdings_table, read_source, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp, usable_quote
from observe_xlf_fx_quote import cutoff_for
from probe_iex_quote_freshness import URL

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-equity-receipt-v1")
ATTEMPT = re.compile(r"\d{8}T\d{12}Z")
FEED = "iex"
REQUEST_LEAD = timedelta(seconds=2)


@dataclass(frozen=True)
class IssuerCohort:
    attempt: str
    effective: date
    received: datetime
    digest: str
    symbols: tuple[str, ...]

    @property
    def parameters(self):
        return {"symbols": ",".join(self.symbols), "feed": FEED}


def issuer_cohort(folder, *, available_by=None):
    if not ATTEMPT.fullmatch(folder.name):
        raise ValueError("Unexpected issuer attempt name")
    source = read_source(folder / "holdings.json", "holdings", available_by=available_by)
    if source is None:
        return None
    raw, received, digest = source
    effective, records = holdings_table(raw)
    symbols, _ = equity_tickers(records)
    return IssuerCohort(folder.name, effective, received, digest, tuple(sorted((*symbols, "XLF"))))


def preceding_session(session):
    calendar = schedule(str(session - timedelta(days=14)), session.isoformat())
    if len(calendar) < 2 or calendar.index[-1].date() != session:
        raise ValueError("A preceding exchange session is required for the XLF holdings")
    return calendar.index[-2].date()


def latest_issuer_cohort(parent, as_of, *, effective_through):
    as_of = utc(as_of)
    visible = []
    for folder in safe_path(parent).iterdir():
        if not ATTEMPT.fullmatch(folder.name):
            continue
        attempt = datetime.strptime(folder.name, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
        if attempt > as_of:
            continue
        if not safe_path(folder / "holdings.json").is_file():
            continue
        cohort = issuer_cohort(folder, available_by=as_of)
        if cohort is not None and cohort.effective <= effective_through:
            visible.append(cohort)
    if not visible:
        raise ValueError("No XLF holdings receipt was available before the quote request")
    latest = max((cohort.effective, cohort.received) for cohort in visible)
    candidates = [cohort for cohort in visible if (cohort.effective, cohort.received) == latest]
    if len(candidates) != 1:
        raise ValueError("Ambiguous latest XLF holdings receipt")
    return candidates[0]


def unique_object(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate key in the quote response")
    return values


def quote_coverage(body, symbols, received, as_of):
    envelope = json.loads(body, parse_float=Decimal, object_pairs_hook=unique_object)
    quotes = envelope.get("quotes") if isinstance(envelope, dict) else None
    if not isinstance(quotes, dict) or set(quotes) - set(symbols):
        raise ValueError("Unexpected symbol or envelope in the IEX quote response")
    rows = {}
    for symbol in symbols:
        if symbol not in quotes:
            rows[symbol] = "missing"
            continue
        row = quotes[symbol]
        try:
            event = timestamp(row)
            usable = usable_quote(row)
        except (KeyError, OverflowError, TypeError, ValueError, AttributeError):
            rows[symbol] = "invalid"
            continue
        if event > received:
            rows[symbol] = "event_after_receipt"
        elif received > as_of:
            rows[symbol] = "response_after_cutoff"
        elif not usable:
            rows[symbol] = "unusable"
        elif as_of - event > LOOKBACK:
            rows[symbol] = "stale"
        else:
            rows[symbol] = "two_sided"
    return {
        "received_symbols": len(quotes),
        "counts": dict(Counter(rows.values())),
        "symbols": rows,
    }


def replay_capture(path, issuer_root, session, cutoff, *, available_by=None):
    original = safe_path(path).read_bytes()
    record = json.loads(original)
    received = utc(datetime.fromisoformat(record["received_at_utc"]))
    if available_by is not None and received > utc(available_by):
        return None
    attempt = record["issuer_attempt"]
    if not ATTEMPT.fullmatch(attempt):
        raise ValueError("Unexpected archived issuer attempt name")
    requested = utc(datetime.fromisoformat(record["requested_at_utc"]))
    cohort = issuer_cohort(safe_path(issuer_root / attempt), available_by=requested)
    if cohort is None:
        raise ValueError("Pinned XLF holdings were unavailable when the request began")
    body = base64.b64decode(record["body"], validate=True)
    if (
        record["endpoint"] != URL
        or record["parameters"] != cohort.parameters
        or record["issuer_receipt_sha256"] != cohort.digest
        or record["session_date_et"] != session.isoformat()
        or record["cutoff_utc"] != (cutoff.isoformat() if cutoff else None)
        or record["response_sha256"] != sha256(body).hexdigest()
        or not cohort.received <= requested <= received
        or cutoff is not None
        and not cutoff - REQUEST_LEAD <= requested < cutoff
    ):
        raise ValueError("XLF quote archive provenance disagrees")
    basis_matches = cohort.effective == preceding_session(session)
    coverage = None
    error = record["transport_error"]
    if record["http_status"] == 200 and error is None:
        try:
            coverage = quote_coverage(body, cohort.symbols, received, cutoff or received)
        except (UnicodeError, ValueError):
            error = "invalid_quote_response"
    count = coverage["counts"].get("two_sided", 0) if coverage else 0
    all_qualified = cutoff is not None and basis_matches and count == len(cohort.symbols)
    return cohort, {
        "scope": "xlf_equity_quote_receipt_only",
        "feed": FEED,
        "session_date_et": session.isoformat(),
        "request_started_at_utc": requested.isoformat(),
        "response_received_at_utc": received.isoformat(),
        "cutoff_utc": record["cutoff_utc"],
        "holdings_date_et": cohort.effective.isoformat(),
        "holdings_match_preceding_session": basis_matches,
        "holdings_receipt_sha256": cohort.digest,
        "quote_receipt_sha256": sha256(original).hexdigest(),
        "http_status": record["http_status"],
        "error": error,
        "requested_symbols": len(cohort.symbols),
        "all_equities_qualified_at_cutoff": all_qualified,
        "coverage": coverage,
    }


def verify_capture(path, issuer_root, session, cutoff):
    _, report = replay_capture(path, issuer_root, session, cutoff)
    return report


def capture(path, issuer_root, session, cutoff):
    credentials = Credentials.from_environment()
    previous = preceding_session(session)
    now = datetime.now(UTC)
    if cutoff is not None:
        prepare_at = cutoff - timedelta(seconds=6)
        delay = (prepare_at - now).total_seconds()
        if not -6 < delay <= 65:
            raise ValueError("Outside the XLF equity quote preparation window")
        if delay > 0:
            time.sleep(delay)
    cohort = latest_issuer_cohort(issuer_root, datetime.now(UTC), effective_through=previous)
    if cutoff is not None:
        delay = (cutoff - REQUEST_LEAD - datetime.now(UTC)).total_seconds()
        if delay > 0:
            time.sleep(delay)
    requested = datetime.now(UTC)
    if cutoff is not None and not cutoff - REQUEST_LEAD <= requested < cutoff:
        raise ValueError("Outside the XLF equity quote request window")
    status, body, error = None, b"", None
    try:
        response = requests.get(
            URL,
            params=cohort.parameters,
            headers={
                "APCA-API-KEY-ID": credentials.key,
                "APCA-API-SECRET-KEY": credentials.secret,
                "Accept-Encoding": "identity",
            },
            allow_redirects=False,
            timeout=(2, 3),
        )
        received = datetime.now(UTC)
        status, body = response.status_code, response.content
    except requests.RequestException as failure:
        received = datetime.now(UTC)
        error = type(failure).__name__
    publish(
        path,
        {
            "endpoint": URL,
            "parameters": cohort.parameters,
            "issuer_attempt": cohort.attempt,
            "issuer_receipt_sha256": cohort.digest,
            "session_date_et": session.isoformat(),
            "cutoff_utc": cutoff.isoformat() if cutoff else None,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": received.isoformat(),
            "http_status": status,
            "transport_error": error,
            "transport_version": version("requests"),
            "response_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "capture", "verify"))
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--preflight-attempt", help="Use a saved preflight in verify mode")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        issuer_root = safe_path(root / ISSUER_ARCHIVE / args.session.isoformat())
        cutoff = cutoff_for(args.session)
        folder = safe_path(root / ARCHIVE / args.session.isoformat())
        if args.preflight_attempt:
            if args.mode != "verify" or not ATTEMPT.fullmatch(args.preflight_attempt):
                raise ValueError("Expected verify mode and the UTC preflight identifier")
            cutoff = None
            path = safe_path(folder / "preflight" / f"{args.preflight_attempt}.json")
        elif args.mode == "preflight":
            cutoff = None
            path = safe_path(folder / "preflight" / f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}.json")
        else:
            path = safe_path(folder / "capture.json")
        if args.mode != "verify" and not path.exists():
            capture(path, issuer_root, args.session, cutoff)
        result = verify_capture(path, issuer_root, args.session, cutoff)
        destination = safe_path(path.with_name(f"{path.stem}-check.json"))
        publish(destination, result)
    except (*INCOMPLETE, MissingCredentials) as error:
        parser.error(str(error))
    summary = {key: value for key, value in result.items() if key != "coverage"}
    if coverage := result["coverage"]:
        summary.update(received_symbols=coverage["received_symbols"], counts=coverage["counts"])
    print(json.dumps(summary, sort_keys=True))
    print(f"Equity quote receipt: {destination}")
    if result["http_status"] != 200 or result["coverage"] is None:
        return 1
    return int(cutoff is not None and not result["all_equities_qualified_at_cutoff"])


if __name__ == "__main__":
    raise SystemExit(main())
