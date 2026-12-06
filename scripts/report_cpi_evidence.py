"""Report receipt-backed core CPI figures for a named edition at a UTC cutoff."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

import audit_c29_cpi_vintages as vintages
import observe_c29_cpi_release as observer
import scheduled_publisher_receipts as receipts
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check

HISTORICAL_ARCHIVE = "tmpcsl1pwrg"
HISTORICAL_SHA256 = "b8b99e87157590f898ce6da55da94188a943aea3f2ed369652213b77d08665c4"
HISTORICAL_EDITIONS = tuple(f"{month:%Y-%m}" for month in vintages.MONTHS[2:])
EDITIONS = (*HISTORICAL_EDITIONS, observer.REFERENCE_MONTH)
SERIES = {"core": "Core CPI", "goods": "Core goods", "services": "Core services"}
FIELDS = {"index_level": "Index level", "monthly_change_percent": "Monthly change"}
LINK_LABELS = {
    "dated_table_a": "Dated BLS Table A",
    "alfred_csv": "ALFRED vintage CSV",
    "bls_api": "BLS Public Data API",
}


def previous(month):
    return f"{date.fromisoformat(month + '-01') - timedelta(days=1):%Y-%m}"


def fact(value, basis, inputs=None):
    result = {"value": value, "basis": basis}
    if inputs is not None:
        result["inputs"] = inputs
    return result


def historical(root, edition, cutoff):
    folder = checked(root / vintages.ARCHIVE / "preflight" / HISTORICAL_ARCHIVE)
    archive = vintages.verify(folder, cutoff)
    if archive["status"] == "not_observed":
        return {}, {}, {}, "not_observed"
    if archive.get("report_sha256") != HISTORICAL_SHA256 or archive["status"] != "verified":
        raise ValueError("CPI evidence archive differs from the bound vintage audit")
    edition_data = archive["editions"][edition]
    sources = {}
    batch = 1 if edition in HISTORICAL_EDITIONS[:5] else 2
    urls = vintages.source_urls()
    for series in SERIES:
        receipt = f"{series}-{batch}"
        fields = {}
        for month, cell in edition_data["series"][series].items():
            if not cell["matches"]:
                raise ValueError(f"Unreconciled historical CPI field for {series} in {month}")
            fields[month] = {
                "index_level": fact(cell["month_index"], "alfred_release_day_vintage_index"),
                "monthly_change_percent": fact(
                    cell["published_monthly_change_percent"],
                    "bls_table_a_transcription_checked_against_alfred",
                    {
                        "beginning_month": previous(month),
                        "beginning_index": cell["prior_month_index"],
                        "ending_index": cell["month_index"],
                        "alfred_rounded_change_percent": cell["alfred_rounded_change_percent"],
                    },
                ),
            }
        sources[f"vintage-{series}"] = {
            "series": series,
            "available_at_utc": archive["available_at_utc"],
            "source_urls": {
                "dated_table_a": edition_data["bls_table_a_url"],
                "alfred_csv": urls[receipt],
            },
            "report_sha256": HISTORICAL_SHA256,
            "receipt_sha256": archive["receipt_sha256"][receipt],
            "fields": fields,
        }
    schedule = {
        "release_date_et": edition_data["release_date_et"],
        "historical_available_at_utc": archive["historical_available_at_utc"],
    }
    return sources, {}, schedule, "observed"


def collect_attempts(folder, baseline, cutoff):
    attempts = {}
    for name, start in observer.SLOTS.items():
        try:
            attempts.update(
                receipts.replay(
                    folder,
                    cutoff,
                    {name: start},
                    lambda slot, clock: observer.reconstruct(slot, clock, baseline),
                )
            )
        except observer.UNREADABLE as error:
            attempts[name] = {"status": "invalid_archive", "reason": str(error)}
    return attempts


def api_sources(attempts, periods):
    sources = {}
    for slot, row in attempts.items():
        if row["status"] != "verified":
            continue
        for series in SERIES:
            levels = row["levels"][series]
            rates = row["monthly_change_percent"][series]
            fields = {
                month: {
                    "index_level": fact(levels[month], "bls_api_index"),
                    "monthly_change_percent": fact(
                        rates[month],
                        row["rate_basis"],
                        {
                            "beginning_month": previous(month),
                            "beginning_index": levels[previous(month)],
                            "ending_index": levels[month],
                        },
                    ),
                }
                for month in periods
            }
            sources[f"{slot}-{series}"] = {
                "series": series,
                "slot": slot,
                "available_at_utc": row["available_at_utc"],
                "source_urls": {"bls_api": observer.SOURCES[series]},
                "receipt_sha256": row["receipt_sha256"][series],
                "fields": fields,
            }
    return sources


def prospective(root, periods, cutoff):
    schedule = {
        "release_date_et": observer.RELEASE_DAY.isoformat(),
        "scheduled_at_utc": observer.RELEASE.isoformat(),
        "schedule_url": observer.SCHEDULE_URL,
    }
    baseline = observer.load_baseline(root, cutoff)
    if baseline is None:
        return {}, {}, schedule, "baseline_unavailable"
    schedule["baseline_sha256"] = baseline["sha256"]
    schedule["baseline_available_at_utc"] = baseline["available_at_utc"]
    folder = checked(root / observer.ARCHIVE / "scheduled" / str(observer.RELEASE_DAY))
    attempts = collect_attempts(folder, baseline, cutoff)
    sources = api_sources(attempts, periods)
    summaries = {
        slot: {
            key: row[key]
            for key in (
                "status",
                "available_at_utc",
                "last_source_received_at_utc",
                "published_by_deadline",
                "receipt_sha256",
                "reason",
                "failures",
            )
            if key in row
        }
        for slot, row in attempts.items()
    }
    return sources, summaries, schedule, "observed" if sources else "not_observed"


def summarize(sources, series, period, field):
    values = {
        citation: source["fields"][period][field]["value"]
        for citation, source in sources.items()
        if source["series"] == series
    }
    unique = set(values.values())
    if not unique:
        return {"status": "insufficient", "value": None, "cited_values": values}
    if len(unique) > 1:
        return {"status": "conflict", "value": None, "cited_values": values}
    return {"status": "observed", "value": unique.pop(), "cited_values": values}


def report(root, edition, cutoff):
    periods = (previous(edition), edition)
    if edition == observer.REFERENCE_MONTH:
        sources, attempts, schedule, coverage = prospective(root, periods, cutoff)
    else:
        sources, attempts, schedule, coverage = historical(root, edition, cutoff)
    claims = {
        series: {
            period: {field: summarize(sources, series, period, field) for field in FIELDS}
            for period in periods
        }
        for series in SERIES
    }
    return {
        "scope": "c29_cpi_release_evidence_v1",
        "edition": edition,
        "as_of_utc": cutoff.isoformat(),
        "coverage": coverage,
        **schedule,
        "claims": claims,
        "sources": sources,
        "attempts": attempts,
    }


def markdown(report):
    lines = [
        f"# Core CPI evidence · {report['edition']}",
        "",
        f"Evidence cutoff in UTC `{report['as_of_utc']}`",
        f"Coverage · {report['coverage'].replace('_', ' ')}",
        "",
        "| Series | Reference month | Index level | Monthly change | Evidence |",
        "| --- | --- | --- | --- | --- |",
    ]
    for series, months in report["claims"].items():
        for month, fields in months.items():
            citations = dict.fromkeys(
                key for claim in fields.values() for key in claim["cited_values"]
            )
            displayed = [
                f"{claim['value']}{suffix}" if claim["value"] is not None else claim["status"]
                for claim, suffix in zip(fields.values(), ("", "%"), strict=True)
            ]
            labels = ", ".join(f"[{citation}](#{citation})" for citation in citations) or "—"
            lines.append(
                f"| {SERIES[series]} | {month} | {displayed[0]} | {displayed[1]} | {labels} |"
            )
            for field, claim in fields.items():
                if claim["status"] == "conflict":
                    suffix = "%" if field == "monthly_change_percent" else ""
                    variants = ", ".join(
                        f"[{citation}](#{citation}) {value}{suffix}"
                        for citation, value in claim["cited_values"].items()
                    )
                    lines.append(f"|  |  |  |  | **{FIELDS[field]} conflict.** {variants} |")
    if report["sources"]:
        lines.extend(("", "## Source snapshots", ""))
    for citation, source in report["sources"].items():
        links = " · ".join(
            f"[{LINK_LABELS[name]}]({url})" for name, url in source["source_urls"].items()
        )
        lines.extend(
            (f"### {citation}", "", f"Available `{source['available_at_utc']}`. {links}", "")
        )
    if report["attempts"]:
        lines.extend(("", "## Publisher samples", ""))
        for slot, row in report["attempts"].items():
            availability = f" · `{row['available_at_utc']}`" if "available_at_utc" in row else ""
            missed = (
                " · publication after slot deadline"
                if row.get("published_by_deadline") is False
                else ""
            )
            status = row["status"].replace("_", " ")
            lines.append(f"- {slot} · {status}{availability}{missed}")
    if report["edition"] in HISTORICAL_EDITIONS:
        lines.extend(
            (
                "",
                "Historical intraday availability is unknown. "
                "The displayed clocks refer to the local audit.",
            )
        )
    else:
        lines.extend(
            (
                "",
                f"Scheduled release in UTC `{report['scheduled_at_utc']}`. "
                "Monthly changes are calculated from the archived BLS API index levels.",
            )
        )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edition", required=True, choices=EDITIONS)
    parser.add_argument("--as-of", required=True, type=stamp)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        if args.as_of > now_utc():
            raise ValueError("The source cutoff must be in the past or present")
        root = _check(args.root, collection=True)
        result = report(root, args.edition, args.as_of)
    except observer.UNREADABLE as error:
        parser.error(str(error))
    print(markdown(result) if args.format == "markdown" else json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
