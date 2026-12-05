import base64
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_opening_h41_liquidity as observer  # noqa: E402
import opening_context_receipts as context  # noqa: E402


def write_attempt(monkeypatch, folder, slot, started, committed, *, missing_latest=False):
    def get(url):
        role = next(
            role for role, day in observer.RELEASES.items() if observer.release_url(day) == url
        )
        released = observer.RELEASES[role]
        reference = observer.REFERENCE_WEEKS[role]
        missing = role == "latest" and missing_latest
        body = (
            b""
            if missing
            else f"""
        <div class="dates">Release Date: {released:%B %d, %Y}</div>
        <table>
          <thead><tr>
            <td>Reserve Bank credit, related items, and reserve balances of depository<br>
              institutions</td>
            <td>Averages of daily figures</td><td id="week">Week ended {reference:%b %d, %Y}</td>
          </tr></thead>
          <tbody>
            <tr><td>U.S. Treasury, General Account</td><td header="week">200</td></tr>
            <tr><td>Reserve balances with Federal Reserve Banks</td><td header="week">1000</td></tr>
          </tbody>
        </table>
        """.encode()
        )
        return {
            "url": url,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": (started + timedelta(microseconds=1)).isoformat(),
            "http_status": 404 if missing else 200,
            "error": None,
            "body": base64.b64encode(body).decode(),
            "body_sha256": sha256(body).hexdigest(),
        }

    monkeypatch.setattr(observer, "request", get)
    monkeypatch.setattr(observer, "now_utc", lambda: committed)
    observer.capture(folder, slot)


@pytest.mark.parametrize("delay", [timedelta(0), timedelta(microseconds=1)])
def test_two_releases_use_the_archive_clock_and_keep_the_prior_verified_version(
    tmp_path, monkeypatch, delay
):
    folder = tmp_path / observer.ARCHIVE
    preflight = datetime(2026, 12, 5, 12, 30, tzinfo=UTC)
    write_attempt(monkeypatch, folder, "preflight", preflight, preflight + timedelta(seconds=1))
    before_release = datetime(2026, 12, 10, 21, 26, tzinfo=UTC)
    write_attempt(
        monkeypatch,
        folder,
        "before_release",
        before_release,
        before_release + timedelta(seconds=1),
        missing_latest=True,
    )
    morning = observer.CUTOFF - timedelta(minutes=1)
    write_attempt(monkeypatch, folder, "morning_retry", morning, observer.CUTOFF + delay)

    before = observer.audit(folder, observer.CUTOFF - timedelta(microseconds=1))
    assert not before["expected_pair_visible_by_cutoff"]
    assert before["attempts"]["before_release"]["documents"]["latest"]["http_status"] == 404
    assert set(before["first_verified_documents"]) == {"previous"}

    result = context.opening_context_status(tmp_path, observer.OPENING, observer.CUTOFF + delay)
    report = result["h41_liquidity"]
    assert report["status"] == ("observed_late" if delay else "verified_by_cutoff")
    assert report["pair_available_at_utc"] == (observer.CUTOFF + delay).isoformat()
    assert report["evidence"]["first_verified_documents"]["previous"]["slot"] == "preflight"
    assert report["evidence"]["first_verified_documents"]["latest"]["slot"] == "morning_retry"


def test_report_does_not_retroactively_add_h41_to_an_earlier_receipt(tmp_path):
    then = context.H41_SCHEDULE_START - timedelta(microseconds=1)
    assert "h41_liquidity" not in context.opening_context_status(tmp_path, observer.OPENING, then)
    pending = context.opening_context_status(tmp_path, observer.OPENING, context.H41_SCHEDULE_START)
    assert pending["h41_liquidity"]["status"] == "pending"
