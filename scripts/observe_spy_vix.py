"""Capture public VIX closes and audit their local receipt times for SPY research."""

import argparse
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from uuid import uuid4

from check_forward_coverage import DEFAULT_ROOT
from check_spy_issuer_availability import FIRST_CLOSE
from observe_spy_cash_rates import EASTERN, END
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response
from vix_source import CBOE, cboe_closes

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-vix-observations-v1")
FIRST_SESSION = date.fromisoformat(FIRST_CLOSE)
REGULAR_DISSEMINATION_END_ET = time(16, 15)


@dataclass(frozen=True)
class VixReceipt:
    requested_at: datetime
    received_at: datetime
    closes: dict[date, Decimal]
    body_sha256: str
    receipt_sha256: str

    def provenance(self):
        return {
            "requested_at_utc": self.requested_at.isoformat(),
            "received_at_utc": self.received_at.isoformat(),
            "source_sha256": self.body_sha256,
            "source_receipt_sha256": self.receipt_sha256,
        }


def capture(archive):
    record = request(CBOE)
    started = stamp(record["requested_at_utc"])
    path = checked_path(archive / f"{started:%Y%m%dT%H%M%S%fZ}-{uuid4().hex}.json")
    publish(path, record)
    return {
        "scope": "cboe_vix_http_capture",
        "received_at_utc": record["received_at_utc"],
        "http_status": record["http_status"],
        "error": record["error"],
        "source_sha256": record["body_sha256"],
        "source_receipt_sha256": sha256(path.read_bytes()).hexdigest(),
    }


def read_receipts(archive, as_of):
    samples, failures = [], []
    for path in sorted(archive.glob("*.json")):
        raw = checked_path(path).read_bytes()
        record = json.loads(raw)
        received = stamp(record["received_at_utc"])
        if received > as_of:
            continue
        receipt_hash = sha256(raw).hexdigest()
        try:
            body, _ = verify_response(record, CBOE, as_of)
            requested = stamp(record["requested_at_utc"])
            if not path.name.startswith(f"{requested:%Y%m%dT%H%M%S%fZ}-"):
                raise ValueError("Cboe request time disagrees with its receipt filename")
            if record["http_status"] != 200 or record["error"] is not None:
                raise ValueError(f"Cboe response {record['error'] or record['http_status']}")
            closes = cboe_closes(body, FIRST_SESSION, END)
        except (InvalidOperation, KeyError, TypeError, ValueError) as error:
            failures.append(
                {
                    "received_at_utc": received.isoformat(),
                    "source_receipt_sha256": receipt_hash,
                    "error": str(error),
                }
            )
        else:
            samples.append(
                VixReceipt(requested, received, closes, record["body_sha256"], receipt_hash)
            )
    samples.sort(key=lambda sample: sample.received_at)
    if any(prior.received_at == current.received_at for prior, current in pairwise(samples)):
        raise ValueError("Cboe responses share an indistinguishable receipt time")
    return samples, failures


def opening_evidence(samples, prior_session, cutoff, as_of):
    minimum_request = utc(datetime.combine(prior_session, REGULAR_DISSEMINATION_END_ET, EASTERN))
    selected, last_response, close = None, None, None
    visible_at = min(as_of, cutoff)
    for sample in samples:
        if not (minimum_request <= sample.requested_at and sample.received_at <= visible_at):
            continue
        value = sample.closes.get(prior_session)
        last_response = {**sample.provenance(), "has_required_close": value is not None}
        if value != close:
            close = value
            selected = (
                {**sample.provenance(), "vix_close": str(value)} if value is not None else None
            )
    return {
        "cutoff_utc": cutoff.isoformat(),
        "cutoff_elapsed": as_of >= cutoff,
        "required_prior_session_et": prior_session.isoformat(),
        "eligible_request_from_utc": minimum_request.isoformat(),
        "selected_close_by_cutoff": selected,
        "latest_eligible_response_by_cutoff": last_response,
    }


def audit(archive, as_of):
    cutoff = utc(as_of)
    samples, failures = read_receipts(archive, cutoff)
    calendar = schedule(FIRST_SESSION.isoformat(), END.isoformat())
    openings = {
        following.Index.date().isoformat(): opening_evidence(
            samples, prior.Index.date(), following.open + timedelta(minutes=2), cutoff
        )
        for prior, following in pairwise(calendar.itertuples())
    }
    return {
        "scope": "observed_cboe_vix_prior_session_close",
        "as_of_utc": cutoff.isoformat(),
        "source_url": CBOE,
        "successful_responses": len(samples),
        "failed_responses": failures,
        "openings": openings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--scheduled", action="store_true")
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode == "capture" or args.as_of > now):
        parser.error("--as-of applies only to current or earlier audit cutoffs")
    if args.scheduled:
        if args.mode != "capture":
            parser.error("--scheduled applies only to capture")
        day = now.astimezone(EASTERN).date()
        if not FIRST_SESSION <= day <= END:
            print(json.dumps({"status": "outside_observation_window", "request_date_et": str(day)}))
            return 0
    try:
        archive = checked_path(_check(args.root, collection=True) / ARCHIVE)
        report = capture(archive) if args.mode == "capture" else audit(archive, args.as_of or now)
        print(json.dumps(report, indent=2))
        return int(args.mode == "capture" and report["http_status"] != 200)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
