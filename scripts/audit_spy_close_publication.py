"""Bracket observed availability of State Street's dated SPY official close."""

import argparse
import json
from datetime import UTC, date, datetime
from hashlib import sha256
from itertools import groupby
from pathlib import Path

import observe_sector_closes as issuer
from check_forward_coverage import DEFAULT_ROOT
from observe_sector_distributions import capture_paths, parse_time
from probe_sector_quote_clock import checked_path

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-close-publication-v1")
VERSION_ARCHIVE = Path("data/quarantine/spy-close-publication-versions-v1")
SYMBOL = "SPY"


def observed_responses(archive, session, at, *, include_versions=False):
    result = []
    for path in capture_paths(archive):
        if path.parents[1].name < session.isoformat():
            continue
        if path.stem != SYMBOL:
            raise ValueError("Unexpected symbol in the SPY close archive")
        raw = checked_path(path).read_bytes()
        record = json.loads(raw)
        received = parse_time(record["observed_at_utc"])
        if received > at:
            continue
        requested = parse_time(record["requested_at_utc"])
        if path.parents[1].name != requested.astimezone(issuer.EASTERN).date().isoformat():
            raise ValueError("SPY close receipt is in the wrong observation date")
        evidence = {
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": received.isoformat(),
            "receipt_sha256": sha256(raw).hexdigest(),
            "body_sha256": record["sha256"],
        }
        if include_versions and "response_headers" in record:
            evidence["response_headers"] = record["response_headers"]
        try:
            observed_day, price = issuer.observed_close(record, SYMBOL)
        except (EOFError, KeyError, OSError, TypeError, ValueError):
            evidence["status"] = "unverifiable_response"
        else:
            evidence["observed_session_et"] = observed_day
            if include_versions:
                evidence["observed_close_price"] = price
            if observed_day == session.isoformat():
                evidence["status"] = "target_close_visible"
            else:
                evidence["status"] = (
                    "earlier_close_label"
                    if observed_day < session.isoformat()
                    else "later_close_label"
                )
        result.append((received, evidence))
    return sorted(result, key=lambda item: (item[0], item[1]["receipt_sha256"]))


def publication_versions(responses):
    versions = []
    latest_page = None
    stale_after_first_target = 0
    for received, group in groupby(responses, key=lambda item: item[0]):
        verified = [row for _, row in group if "observed_close_price" in row]
        if not verified:
            continue
        states = {(row["observed_session_et"], row["observed_close_price"]) for row in verified}
        latest_page = (
            verified[0]
            if len(states) == 1
            else {
                "received_at_utc": received.isoformat(),
                "status": "conflicting_verified_pages",
                "receipts": verified,
            }
        )
        if versions:
            stale_after_first_target += sum(
                row["status"] == "earlier_close_label" for row in verified
            )
        targets = [row for row in verified if row["status"] == "target_close_visible"]
        if len({row["observed_close_price"] for row in targets}) > 1:
            raise ValueError("Conflicting target close prices share one receipt time")
        if targets and (
            not versions
            or targets[0]["observed_close_price"] != versions[-1]["observed_close_price"]
        ):
            versions.append(targets[0])
    return {
        "target_close_versions": versions,
        "verified_earlier_labels_after_first_target": stale_after_first_target,
        "latest_verified_page": latest_page,
    }


def audit(root, session, at, *, include_versions=False):
    at = utc(at)
    day = session.isoformat()
    calendar = schedule(day, day)
    if calendar.empty:
        raise ValueError("Expected a scheduled SPY session")
    close = calendar.close.iloc[0]
    responses = observed_responses(
        checked_path(root / issuer.SPY_ARCHIVE), session, at, include_versions=include_versions
    )
    first_target = next(
        ((time, row) for time, row in responses if row["status"] == "target_close_visible"), None
    )
    stale_before_target = [
        (time, row)
        for time, row in responses
        if row["status"] == "earlier_close_label"
        and (first_target is None or time < first_target[0])
    ]
    last_stale = stale_before_target[-1] if stale_before_target else None
    report = {
        "scope": "spy_issuer_official_close_receipt_bracket",
        "session_date_et": day,
        "scheduled_close_utc": close.isoformat(),
        "evidence_as_of_utc": at.isoformat(),
        "status": "observed" if first_target else ("pending" if at < close else "not_observed"),
        "last_earlier_label_before_first_target": last_stale[1] if last_stale else None,
        "first_target_receipt": first_target[1] if first_target else None,
        "observations": [row for _, row in responses],
    }
    if last_stale and first_target:
        report["receipt_bracket_seconds"] = (first_target[0] - last_stale[0]).total_seconds()
    if include_versions:
        report.update(publication_versions(responses))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=parse_time)
    parser.add_argument("--include-versions", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing forward archive")
        now = datetime.now(UTC)
        at = args.as_of if args.as_of is not None else now
        if at > now:
            raise ValueError("The archive check requires a current or earlier clock")
        report = audit(root, args.session, at, include_versions=args.include_versions)
        if args.retain:
            archive = VERSION_ARCHIVE if args.include_versions else ARCHIVE
            save = root / archive / str(args.session) / f"{at:%Y%m%dT%H%M%S.%fZ}.json"
            publish(checked_path(save), report)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
