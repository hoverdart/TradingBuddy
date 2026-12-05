"""Verify a signed FDIC margin hypothesis and report its source eligibility."""

import argparse
import json
import subprocess
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from audit_opening_fdic_margins import (
    ARCHIVE,
    PROFILE,
    linked_document,
    reconcile,
    source_document,
    verify_edition,
)
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked
from public_http_receipt import now_utc, stamp
from pydantic import Field, StringConstraints, model_validator

from buddycore.contracts import UTCDateTime, utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.proposal import ProposalRecord, verified_proposal
from tradingbuddy.research.registration import publish

REVIEW_ARCHIVE = Path("data/quarantine/research-proposal-reviews-v1")
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ReceiptHashes(ProposalRecord):
    overview: Hash
    press: Hash
    briefing: Hash


class Edition(ProposalRecord):
    year: Annotated[int, Field(ge=1900, le=2100)]
    quarter: Annotated[int, Field(ge=1, le=4)]
    publisher_release_date: date
    industry_margin_percent: Annotated[str, StringConstraints(pattern=r"^[0-9]+\.[0-9]{2}$")]
    published_qoq_basis_points: int
    overview_disagrees: bool
    receipt_sha256: ReceiptHashes

    @property
    def edition_id(self) -> str:
        return f"{self.year}-Q{self.quarter}"


class FdicProposal(ProposalRecord):
    schema_version: Literal[1]
    kind: Literal["fdic_margin_source_feasibility"]
    proposal_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)+$")]
    lead_id: Annotated[str, StringConstraints(pattern=r"^C[1-9][0-9]*$")]
    authored_at: UTCDateTime
    hypothesis: Text
    comparator: Text
    limitations: Annotated[tuple[Text, ...], Field(min_length=1)]
    unresolved: Annotated[tuple[Text, ...], Field(min_length=1)]
    editions: Annotated[tuple[Edition, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_editions(self) -> "FdicProposal":
        if len({item.edition_id for item in self.editions}) != len(self.editions):
            raise ValueError("Proposal contains duplicate reporting editions")
        return self


def _read_receipt(folder: Path, name: str, expected: str) -> dict:
    raw = checked(folder / f"{name}.json").read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"Bound FDIC receipt has changed for {name}")
    return json.loads(raw)


def review_edition(folder: Path, edition: Edition, cutoff: datetime) -> dict:
    edition_id = edition.edition_id
    hashes = edition.receipt_sha256.model_dump()
    receipts = {}
    missing = []
    for role, digest in hashes.items():
        try:
            receipts[role] = _read_receipt(folder, f"{edition_id}-{role}", digest)
        except FileNotFoundError:
            missing.append(role)
    unavailable = sorted(
        missing
        + [role for role, record in receipts.items() if stamp(record["received_at_utc"]) > cutoff]
    )
    if unavailable:
        return {"status": "source_unavailable_at_cutoff", "unavailable_roles": unavailable}

    overview, overview_receipt = source_document(
        receipts["overview"], f"{PROFILE}-q{edition.quarter}-{edition.year}", cutoff
    )
    press, press_receipt = source_document(
        receipts["press"], linked_document(overview, "press-releases"), cutoff
    )
    briefing, briefing_receipt = source_document(
        receipts["briefing"], linked_document(overview, "speeches"), cutoff
    )
    verify_edition(overview, briefing, edition.year, edition.quarter)
    sources = {"overview": overview_receipt, "press": press_receipt, "briefing": briefing_receipt}
    try:
        facts = reconcile(overview, press, briefing)
    except ValueError as error:
        return {
            "status": "dated_sources_disagree",
            "reason": str(error),
            "sources": sources,
            "receipt_sha256": hashes,
        }
    expected = edition.model_dump(mode="json", exclude={"year", "quarter", "receipt_sha256"})
    disagreements = sorted(field for field, value in expected.items() if facts[field] != value)
    first_day = date.fromisoformat(facts["publisher_release_date"]) + timedelta(days=1)
    openings = schedule(first_day.isoformat(), (first_day + timedelta(days=7)).isoformat())
    opens_at = openings.iloc[0]["open"]
    dated_ready_at = max(
        stamp(item["received_at_utc"]) for item in (press_receipt, briefing_receipt)
    )
    return {
        "status": "claims_disagree" if disagreements else "claims_verified",
        "disagreeing_fields": disagreements,
        "facts": facts,
        "sources": sources,
        "receipt_sha256": hashes,
        "first_open_session_et": openings.index[0].date().isoformat(),
        "first_open_utc": opens_at.isoformat(),
        "dated_sources_received_by_first_open": dated_ready_at <= opens_at,
    }


def review(proposal: FdicProposal, folder: Path, cutoff: datetime, signature: dict) -> dict:
    cutoff = utc(cutoff)
    rows = {item.edition_id: review_edition(folder, item, cutoff) for item in proposal.editions}
    return {
        "scope": "signed_research_proposal_source_feasibility",
        "proposal_id": proposal.proposal_id,
        "lead_id": proposal.lead_id,
        "proposal_authored_at_utc": proposal.authored_at.isoformat(),
        "source_review_cutoff_utc": cutoff.isoformat(),
        "signature": signature,
        "unresolved": list(proposal.unresolved),
        "editions": rows,
        "summary": {
            "editions": len(rows),
            "verified_claims": sum(row["status"] == "claims_verified" for row in rows.values()),
            "claim_disagreements": sum(row["status"] == "claims_disagree" for row in rows.values()),
            "dated_source_disagreements": sum(
                row["status"] == "dated_sources_disagree" for row in rows.values()
            ),
            "unavailable": sum(
                row["status"] == "source_unavailable_at_cutoff" for row in rows.values()
            ),
            "supported_opening_receipts": sum(
                row["status"] == "claims_verified" and row["dated_sources_received_by_first_open"]
                for row in rows.values()
            ),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proposal", type=Path)
    parser.add_argument("--signature", required=True, type=Path)
    parser.add_argument("--allowed-signers", required=True, type=Path)
    parser.add_argument("--principal", required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        raw, signature = verified_proposal(
            args.proposal, args.signature, args.allowed_signers, args.principal
        )
        proposal = FdicProposal.model_validate_json(raw)
        root = _check(args.root, collection=True)
        report = review(proposal, checked(root / ARCHIVE), args.as_of or now_utc(), signature)
        if args.retain:
            report_hash = sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
            publish(checked(root / REVIEW_ARCHIVE / f"{report_hash}.json"), report)
    except (KeyError, OSError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
