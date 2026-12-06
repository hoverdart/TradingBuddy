"""Verify one CPI or FDIC claim against exact fields at a UTC cutoff."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

import report_cpi_evidence as cpi
import report_fdic_margin_evidence as fdic
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check

UNITS = {
    "index_level": "index_points",
    "monthly_change_percent": "percent",
    "industry_margin_percent": "percent",
    "quarter_over_quarter_basis_points": "basis_points",
    "quarter_over_quarter_direction": "direction",
}


def normalized(value, unit):
    if unit == "direction":
        if value in {"increased", "decreased"}:
            return value
    else:
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            pass
        else:
            if number.is_finite():
                return number
    raise ValueError(f"Expected a finite value in {unit} for this question")


def cpi_claim(report, series, month, field):
    claim = report["claims"][series][month][field]
    evidence = []
    for citation, value in claim["cited_values"].items():
        source = report["sources"][citation]
        fact = source["fields"][month][field]
        if source["series"] != series or fact["value"] != value:
            raise ValueError("CPI citation disagrees with its field")
        evidence.append(
            {
                "citation_id": f"{report['edition']}/{citation}#{series}/{month}/{field}",
                "source_citation_id": citation,
                "field_path": ["fields", month, field],
                "available_at_utc": source["available_at_utc"],
                "receipt_sha256": source["receipt_sha256"],
                "source_urls": source["source_urls"],
                **({"report_sha256": source["report_sha256"]} if "report_sha256" in source else {}),
                **fact,
            }
        )
    return claim, evidence


def fdic_claim(report, field):
    claim = report["claims"][field]
    by_id = {
        source["citation_id"]: source
        for source in report["sources"].values()
        if source["status"] == "verified"
    }
    evidence = []
    for name, values in (
        (field, claim["cited_values"]),
        ("quarter_over_quarter_direction", claim.get("conflicting_directions", {})),
    ):
        for citation, value in values.items():
            source = by_id[citation]
            if source["facts"][name] != value:
                raise ValueError("FDIC citation disagrees with its field")
            evidence.append(
                {
                    "citation_id": f"{citation}#{name}",
                    "source_citation_id": citation,
                    "field_path": ["facts", name],
                    "value": value,
                    "available_at_utc": source["available_at_utc"],
                    "receipt_sha256": source["receipt_sha256"],
                    "source_urls": {"fdic": source["url"]},
                    "excerpt": source["excerpt"],
                    "dependency_citation_ids": source["dependency_citation_ids"],
                }
            )
    return claim, evidence


def review(root, edition, cutoff, field, expected, cited=(), *, cpi_series=None, month=None):
    unit = UNITS[field]
    target = normalized(expected, unit)
    if cpi_series is None:
        source = fdic.registered_report(root, edition, cutoff)
        claim, evidence = fdic_claim(source, field)
        subject = {"source": "fdic", "edition": edition}
    else:
        source = cpi.report(root, edition, cutoff)
        claim, evidence = cpi_claim(source, cpi_series, month, field)
        subject = {"source": "cpi", "edition": edition, "series": cpi_series, "month": month}
    if claim["status"] in {"insufficient", "conflict"}:
        status = claim["status"]
    else:
        status = "supported" if normalized(claim["value"], unit) == target else "contradicted"
    if any(stamp(item["available_at_utc"]) > cutoff for item in evidence):
        raise ValueError("Claim evidence exceeds the selected availability cutoff")
    decisive = {item["citation_id"] for item in evidence}
    result = {
        "scope": "release_field_claim_review_v1",
        "as_of_utc": cutoff.isoformat(),
        "claim": {**subject, "field": field, "unit": unit, "expected": expected},
        "status": status,
        "observed_value": claim["value"],
        "evidence": evidence,
    }
    if cited:
        given = set(cited)
        result["citation_check"] = {
            "matches": given == decisive and len(cited) == len(given),
            "unrelated_or_unavailable": sorted(given - decisive),
            "missing": sorted(decisive - given),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    question = parser.add_mutually_exclusive_group(required=True)
    question.add_argument("--cpi", nargs=3, metavar=("SERIES", "MONTH", "FIELD"))
    question.add_argument("--fdic", choices=fdic.FIELDS, metavar="FIELD")
    parser.add_argument("--edition", required=True)
    parser.add_argument("--as-of", required=True, type=stamp)
    parser.add_argument("--expected", required=True, help="Value in the requested field's units")
    parser.add_argument("--cite", action="append", default=[], help="Check a supplied citation ID")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    series = month = None
    field = args.fdic
    if args.cpi is not None:
        series, month, field = args.cpi
        if (
            args.edition not in cpi.EDITIONS
            or series not in cpi.SERIES
            or field not in cpi.FIELDS
            or month not in (cpi.previous(args.edition), args.edition)
        ):
            parser.error("Choose a registered CPI edition, series, month, and field")
    try:
        if args.as_of > now_utc():
            raise ValueError("The source cutoff must be in the past or present")
        result = review(
            _check(args.root, collection=True),
            args.edition,
            args.as_of,
            field,
            args.expected,
            args.cite,
            cpi_series=series,
            month=month,
        )
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return (
        0
        if result["status"] == "supported" and result.get("citation_check", {}).get("matches", True)
        else 3
    )


if __name__ == "__main__":
    raise SystemExit(main())
