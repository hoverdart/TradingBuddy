"""Show which archived FDIC statements support an edition's margin figures at a cutoff."""

import argparse
import json
import re
from hashlib import sha256
from html import escape
from pathlib import Path

from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from fdic_margin_source import (
    ARCHIVE,
    MARGIN,
    PROFILE,
    linked_document,
    margin_summary,
    overview_matches,
    publication_day,
    source_document,
    verify_edition,
)
from opening_receipt_publication import checked
from public_http_receipt import now_utc, stamp
from review_fdic_margin_proposal import FdicProposal, _read_receipt

from tradingbuddy.data.access import _check

SUITE = "source-review-fdic-v1"
PROPOSAL = Path("research/proposals/c19-fdic-margin-opening-v1.json")
FIELDS = {
    "industry_margin_percent": "Industry net interest margin",
    "quarter_over_quarter_basis_points": "Quarter-over-quarter change (basis points)",
    "quarter_over_quarter_direction": "Quarter-over-quarter direction",
}
ROLES = {"overview": "Quarterly overview", "press": "Press release", "briefing": "Briefing"}
LINKS = {"press": "press-releases", "briefing": "speeches"}


def margin_statement(main, role):
    for node in main.select("p, li"):
        for sentence in re.split(r"\.\s+", node.get_text(" ", strip=True)):
            if MARGIN.search(sentence) is None:
                continue
            fragment = BeautifulSoup(f"<p>{escape(sentence)}</p>", "html.parser")
            level, change, sign = margin_summary(fragment, require_level=role != "overview")
            if any(value is not None for value in (level, change, sign)):
                direction = {1: "increased", -1: "decreased"}.get(sign)
                return sentence, dict(zip(FIELDS, (level, change, direction), strict=True))
    return None, {}


def read_source(folder, edition, role, cutoff, overview=None, overview_receipt=None):
    if role != "overview" and overview is None:
        return None, {"status": "overview_required_at_cutoff"}
    digest = getattr(edition.receipt_sha256, role)
    try:
        record = _read_receipt(folder, f"{edition.edition_id}-{role}", digest)
        if stamp(record["received_at_utc"]) > cutoff:
            return None, {"status": "unavailable_at_cutoff"}
        url = (
            f"{PROFILE}-q{edition.quarter}-{edition.year}"
            if role == "overview"
            else linked_document(overview, LINKS[role])
        )
        main, receipt = source_document(record, url, cutoff)
        publisher_date = None
        if role == "overview":
            if not overview_matches(main, edition.year, edition.quarter):
                raise ValueError("FDIC overview identifies a different quarter")
        else:
            if role == "briefing":
                verify_edition(overview, main, edition.year, edition.quarter)
            publisher_date = publication_day(main)
            if publisher_date != edition.publisher_release_date:
                raise ValueError("The dated FDIC page identifies a different release day")
        excerpt, facts = margin_statement(main, role)
    except FileNotFoundError:
        return None, {"status": "unavailable_at_cutoff"}
    except (KeyError, OSError, TypeError, ValueError) as error:
        return None, {"status": "invalid_source", "reason": str(error)}

    available = stamp(receipt["received_at_utc"])
    if overview_receipt is not None:
        available = max(available, stamp(overview_receipt["available_at_utc"]))
    return main, {
        **receipt,
        "status": "verified",
        "citation_id": f"{edition.edition_id}-{role}",
        "receipt_sha256": digest,
        "available_at_utc": available.isoformat(),
        "publisher_release_date_et": publisher_date.isoformat() if publisher_date else None,
        "dependency_citation_ids": [overview_receipt["citation_id"]] if overview_receipt else [],
        "excerpt": excerpt,
        "facts": {field: value for field, value in facts.items() if value is not None},
    }


def summarize_claim(sources, field):
    evidence = {
        source["citation_id"]: source["facts"][field]
        for source in sources.values()
        if field in source.get("facts", {})
    }
    values = set(evidence.values())
    if len(values) > 1:
        return {"status": "conflict", "value": None, "cited_values": evidence}
    if not values:
        return {"status": "insufficient", "value": None, "cited_values": evidence}
    return {
        "status": "corroborated" if len(evidence) > 1 else "single_source",
        "value": values.pop(),
        "cited_values": evidence,
    }


def report(folder, edition, cutoff):
    overview, overview_receipt = read_source(folder, edition, "overview", cutoff)
    sources = {"overview": overview_receipt}
    for role in LINKS:
        _, sources[role] = read_source(folder, edition, role, cutoff, overview, overview_receipt)
    claims = {field: summarize_claim(sources, field) for field in FIELDS}
    amount = claims["quarter_over_quarter_basis_points"]
    direction = claims["quarter_over_quarter_direction"]
    if amount["cited_values"] and direction["status"] == "conflict":
        amount.update(status="conflict", value=None)
        amount["conflicting_directions"] = direction["cited_values"]
    return {
        "scope": "fdic_margin_source_evidence_v1",
        "edition": edition.edition_id,
        "as_of_utc": cutoff.isoformat(),
        "claims": claims,
        "sources": sources,
    }


def markdown_text(value):
    return re.sub(r"([\\`*_[\]<>|])", r"\\\1", value)


def markdown(report):
    citations = {
        item["citation_id"]: f"[{ROLES[role]}]({item['url']})"
        for role, item in report["sources"].items()
        if item["status"] == "verified"
    }
    lines = [
        f"# FDIC net interest margin · {report['edition']}",
        "",
        f"Evidence cutoff in UTC `{report['as_of_utc']}`",
        "",
        "| Field | Status | Value | Evidence |",
        "| --- | --- | --- | --- |",
    ]
    for field, claim in report["claims"].items():
        value = claim["value"]
        displayed = value if value is not None else "—"
        if field == "industry_margin_percent" and value is not None:
            displayed = f"{value}%"
        ids = dict.fromkeys((*claim["cited_values"], *claim.get("conflicting_directions", {})))
        sources = ", ".join(citations[key] for key in ids) or "—"
        status = claim["status"].replace("_", " ")
        lines.append(f"| {FIELDS[field]} | {status} | {displayed} | {sources} |")
    lines.extend(("", "## Source statements", ""))
    for role, source in report["sources"].items():
        if source["status"] != "verified":
            status = source["status"].replace("_", " ")
            lines.append(f"- **{ROLES[role]}** · {status}")
            continue
        clocks = f"available `{source['available_at_utc']}`"
        if source["available_at_utc"] != source["received_at_utc"]:
            clocks = f"received `{source['received_at_utc']}` · {clocks}"
        lines.append(f"- {citations[source['citation_id']]} · {clocks}")
        if source["excerpt"]:
            lines.extend(("", f"  > {markdown_text(source['excerpt'])}", ""))
    lines.extend(
        (
            "",
            "Availability records the archived local receipt and its source dependencies. "
            "The historical intraday publication clock is unknown.",
            "",
        )
    )
    return "\n".join(lines)


def registered_report(root, edition_id, cutoff):
    repo = Path(__file__).resolve().parents[1]
    registry = checked(repo / "research" / "registrations" / SUITE / "bindings.json")
    bindings = json.loads(registry.read_bytes())
    raw = checked(repo / PROPOSAL).read_bytes()
    if sha256(raw).hexdigest() != bindings["files"][PROPOSAL.as_posix()]:
        raise ValueError("The FDIC edition catalog differs from its registered digest")
    proposal = FdicProposal.model_validate_json(raw)
    edition = next((item for item in proposal.editions if item.edition_id == edition_id), None)
    if edition is None:
        raise ValueError(f"Unknown FDIC edition {edition_id}")
    return report(checked(_check(root, collection=True) / ARCHIVE), edition, cutoff)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edition", required=True, help="Bound edition, for example 2025-Q2")
    parser.add_argument("--as-of", required=True, type=stamp)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        if args.as_of > now_utc():
            raise ValueError("The source cutoff must be in the past or present")
        result = registered_report(args.root, args.edition, args.as_of)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(markdown(result) if args.format == "markdown" else json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
