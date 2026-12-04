"""Compare XLF in the two scheduled IEX latest-quote responses."""

import argparse
import base64
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import observe_employment_entry_quotes as paired
import observe_xlf_equity_quotes as basket
from audit_xlf_basket_sources import ARCHIVE as ISSUER_ARCHIVE
from audit_xlf_basket_sources import INCOMPLETE, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/shared-xlf-quote-v1")
BOOK_FIELDS = ("bp", "ap", "bs", "as")
MILLISECOND = timedelta(milliseconds=1)


def capture_evidence(path, verify, receipt_field, cutoff, as_of):
    """Verify one immutable response and expose its book only if it arrived on time."""
    try:
        path = safe_path(path)
        if not path.exists():
            return {"status": "not_observed"}, None
        raw = path.read_bytes()
        record = json.loads(raw)
        received = utc(datetime.fromisoformat(record[receipt_field]))
        if received > as_of:
            return {"status": "not_observed"}, None

        verified_sha, requested, source_qualification, transport_error = verify(path)
        if verified_sha != sha256(raw).hexdigest():
            raise ValueError("XLF response changed during the comparison")
        evidence = {
            "receipt_sha256": verified_sha,
            "requested_at_utc": requested,
            "received_at_utc": received.isoformat(),
            "http_status": record["http_status"],
            "source_quote_status": source_qualification,
        }
        if record["http_status"] != 200 or transport_error is not None:
            return {**evidence, "status": "response_unavailable", "error": transport_error}, None
        if received > cutoff:
            return {**evidence, "status": "response_after_cutoff"}, None

        body = base64.b64decode(record["body"], validate=True)
        payload = json.loads(body, parse_float=Decimal, object_pairs_hook=basket.unique_object)
        quote = payload["quotes"].get("XLF")
        observation = paired.quote_observation(
            quote, received, cutoff, session_open=cutoff - paired.OPENING_WINDOW
        )
        book = (
            (timestamp(quote), tuple(quote[field] for field in BOOK_FIELDS))
            if observation["status"] == "two_sided"
            else None
        )
        return {**evidence, **observation}, book
    except INCOMPLETE as error:
        return {"status": "unverifiable", "reason": str(error)}, None


def audit(root, as_of):
    as_of = utc(as_of)
    if paired.FEED != basket.FEED:
        raise ValueError("XLF quote comparison requires both requests to use the same feed")
    session = paired.RELEASE
    cutoff = paired.cutoff_for(session)
    day = session.isoformat()
    report = {
        "scope": "xlf_same_feed_quote_observation",
        "feed": paired.FEED,
        "session_date_et": day,
        "cutoff_utc": cutoff.isoformat(),
        "as_of_utc": as_of.isoformat(),
    }
    if as_of < cutoff:
        return {**report, "status": "pending"}

    def verify_paired(path):
        result = paired.replay(path, session)
        return (
            result["receipt_sha256"],
            result["request_started_at_utc"],
            result["symbols"]["XLF"]["status"],
            result["transport_error"],
        )

    def verify_basket(path):
        _, result = basket.replay_capture(
            path, safe_path(root / ISSUER_ARCHIVE / day), session, cutoff
        )
        coverage = result["coverage"]
        return (
            result["quote_receipt_sha256"],
            result["request_started_at_utc"],
            coverage["symbols"]["XLF"] if coverage is not None else None,
            result["error"],
        )

    paired_evidence, paired_book = capture_evidence(
        root / paired.ARCHIVE / day / "capture.json",
        verify_paired,
        "response_received_at_utc",
        cutoff,
        as_of,
    )
    basket_evidence, basket_book = capture_evidence(
        root / basket.ARCHIVE / day / "capture.json",
        verify_basket,
        "received_at_utc",
        cutoff,
        as_of,
    )
    report["inputs"] = {"paired_request": paired_evidence, "basket_request": basket_evidence}
    if paired_book is None or basket_book is None:
        return {**report, "status": "incomplete"}

    paired_event, paired_fields = paired_book
    basket_event, basket_fields = basket_book
    paired_received = datetime.fromisoformat(paired_evidence["received_at_utc"])
    basket_received = datetime.fromisoformat(basket_evidence["received_at_utc"])
    return {
        **report,
        "status": "compared",
        "event_timestamps_match": paired_event == basket_event,
        "top_of_book_prices_and_sizes_match": paired_fields == basket_fields,
        "basket_minus_paired_event_ns": int((basket_event - paired_event).value),
        "basket_minus_paired_receipt_ms": round(
            (basket_received - paired_received) / MILLISECOND, 3
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=datetime.fromisoformat)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    now = datetime.now(UTC)
    try:
        root = _check(args.root, collection=True)
        at = utc(args.as_of) if args.as_of is not None else now
        if at > now or not root.is_dir():
            raise ValueError("Expected an existing archive and a cutoff no later than now")
        report = audit(root, at)
        if args.retain and report["status"] != "pending":
            path = safe_path(
                root / ARCHIVE / report["session_date_et"] / f"{at:%Y%m%dT%H%M%S%fZ}.json"
            )
            publish(path, report)
    except INCOMPLETE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
