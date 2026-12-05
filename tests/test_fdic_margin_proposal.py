import json
import shutil
import subprocess
import sys
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.research.proposal import NAMESPACE, verified_proposal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import review_fdic_margin_proposal as reviewer  # noqa: E402

OPEN = datetime(2025, 8, 27, 13, 30, tzinfo=UTC)


def _edition(folder, *, briefing_at=OPEN, briefing_direction="up"):
    press_url = "https://www.fdic.gov/news/press-releases/2025/fixture"
    briefing_url = "https://www.fdic.gov/news/speeches/2025/fixture"
    release_date = '<div class="news-date">August 26, 2025</div>'
    records = (
        (
            "overview",
            f"{reviewer.PROFILE}-q2-2025",
            "<h2>Second Quarter 2025</h2>"
            f'<a href="{press_url}">Press</a><a href="{briefing_url}">Briefing</a>'
            "<p>The industry net interest margin was down 1 basis point.</p>",
            OPEN - timedelta(minutes=2),
        ),
        (
            "press",
            press_url,
            release_date + "<p>The net interest margin was up 1 basis point to 3.26 percent.</p>",
            OPEN - timedelta(minutes=1),
        ),
        (
            "briefing",
            briefing_url,
            "<h1>Quarterly Banking Profile Second Quarter 2025</h1>"
            + release_date
            + f"<p>The industry’s NIM was {briefing_direction} 1 basis point to 3.26 percent.</p>",
            briefing_at,
        ),
    )
    hashes = {}
    for role, url, content, received in records:
        body = f"<main>{content}</main>".encode()
        record = {
            "url": url,
            "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
            "received_at_utc": received.isoformat(),
            "http_status": 200,
            "error": None,
            "body": b64encode(body).decode(),
            "body_sha256": sha256(body).hexdigest(),
        }
        raw = json.dumps(record).encode()
        (folder / f"2025-Q2-{role}.json").write_bytes(raw)
        hashes[role] = sha256(raw).hexdigest()
    return reviewer.Edition.model_validate_json(
        json.dumps(
            {
                "year": 2025,
                "quarter": 2,
                "publisher_release_date": "2025-08-26",
                "industry_margin_percent": "3.26",
                "published_qoq_basis_points": 1,
                "overview_disagrees": True,
                "receipt_sha256": hashes,
            }
        )
    )


def test_only_observed_and_bound_releases_can_support_the_opening(tmp_path):
    edition = _edition(tmp_path)
    before = reviewer.review_edition(tmp_path, edition, OPEN - timedelta(microseconds=1))
    assert before == {"status": "source_unavailable_at_cutoff", "unavailable_roles": ["briefing"]}

    at_cutoff = reviewer.review_edition(tmp_path, edition, OPEN)
    assert at_cutoff["status"] == "claims_verified"
    assert at_cutoff["first_open_session_et"] == "2025-08-27"
    assert at_cutoff["first_open_utc"] == OPEN.isoformat()
    assert at_cutoff["dated_sources_received_by_first_open"]
    assert at_cutoff["facts"]["overview_qoq_basis_points"] == -1

    later = OPEN + timedelta(microseconds=1)
    late_edition = _edition(tmp_path, briefing_at=later)
    after = reviewer.review_edition(tmp_path, late_edition, later)
    assert after["status"] == "claims_verified"
    assert not after["dated_sources_received_by_first_open"]
    with pytest.raises(ValueError, match="Bound FDIC receipt has changed.*briefing"):
        reviewer.review_edition(tmp_path, edition, later)


def test_missing_source_disagreement_and_proposal_claim_failure_are_distinct(tmp_path):
    edition = _edition(tmp_path)
    reversed_claim = edition.model_copy(update={"published_qoq_basis_points": -1})
    row = reviewer.review_edition(tmp_path, reversed_claim, OPEN)
    assert row["status"] == "claims_disagree"
    assert row["disagreeing_fields"] == ["published_qoq_basis_points"]

    conflict = _edition(tmp_path, briefing_direction="down")
    row = reviewer.review_edition(tmp_path, conflict, OPEN)
    assert row["status"] == "dated_sources_disagree"
    assert "facts" not in row

    (tmp_path / "2025-Q2-press.json").unlink()
    assert reviewer.review_edition(tmp_path, conflict, OPEN) == {
        "status": "source_unavailable_at_cutoff",
        "unavailable_roles": ["press"],
    }


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="OpenSSH signing unavailable")
def test_signature_covers_exact_bytes_and_requires_selected_principal(tmp_path):
    key = tmp_path / "key"
    proposal = tmp_path / "proposal.json"
    signers = tmp_path / "allowed_signers"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
        capture_output=True,
        check=True,
    )
    signers.write_text(f'reviewer namespaces="{NAMESPACE}" {key.with_suffix(".pub").read_text()}')
    raw = b'{"sample": 1}\n'
    proposal.write_bytes(raw)
    subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", NAMESPACE, str(proposal)],
        capture_output=True,
        check=True,
    )
    signature = proposal.with_suffix(".json.sig")
    checked_bytes, proof = verified_proposal(proposal, signature, signers, "reviewer")
    assert checked_bytes == raw
    assert proof["proposal_sha256"] == sha256(raw).hexdigest()
    assert proof["signature_sha256"] == sha256(signature.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="selected principal and trust file"):
        verified_proposal(proposal, signature, signers, "another-reviewer")
    proposal.write_bytes(raw.replace(b"1", b"2"))
    with pytest.raises(ValueError, match="selected principal and trust file"):
        verified_proposal(proposal, signature, signers, "reviewer")
