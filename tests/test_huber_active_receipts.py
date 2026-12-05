import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_forward_health as health  # noqa: E402
import collect_huber_active as active  # noqa: E402
import collect_huber_active_receipts as receipts  # noqa: E402

SESSION = date(2026, 12, 1)


class History:
    def __init__(self, *, interrupted=False):
        self.interrupted = interrupted

    def pages(self, kind, params):
        for index, (stamp, continuation) in enumerate(
            ((params["start"], "continuation"), (params["end"], None))
        ):
            if index and self.interrupted:
                raise OSError("network interrupted after page one")
            payload = {kind: {"XLF": [{"t": stamp}]}, "next_page_token": continuation}
            request = {**params, "page_token": "continuation"} if index else params
            yield Page(
                json.dumps(payload).encode(), payload, request, datetime.now(UTC).isoformat()
            )


@pytest.fixture
def due():
    day = str(SESSION)
    return schedule(day, day).close.iloc[0] + timedelta(minutes=20)


def test_receipts_bind_original_bytes_and_keep_legacy_receipts_unknown(tmp_path, due):
    legacy = tmp_path / "legacy"
    active.collect(legacy, due, History)
    assert receipts.audit(legacy, SESSION)["status"] == "retrieval_receipts_unknown"

    (report,) = receipts.collect(tmp_path, due, History)
    assert report == receipts.audit(tmp_path, SESSION)
    assert report["status"] == "verified"
    assert report["original_market_quote_receipt_times"] == "unknown"
    (attempt,) = report["matching_attempts"]
    assert not attempt["tape_present_at_start"]
    assert len(attempt["page_receipts_utc"]) == 2
    assert attempt["page_receipts_utc"] == sorted(attempt["page_receipts_utc"])
    for name in ("pages.gz", "manifest.json"):
        relative = active.ARCHIVE / str(SESSION) / name
        assert (legacy / relative).read_bytes() == (tmp_path / relative).read_bytes()

    assert receipts.collect(tmp_path, due, lambda: pytest.fail("duplicate fetch")) == []
    assert receipts.audit(tmp_path, SESSION) == report


def test_interrupted_receipts_remain_distinct_from_the_completed_retry(tmp_path, due):
    with pytest.raises(OSError, match="network interrupted"):
        receipts.collect(tmp_path, due, lambda: History(interrupted=True))
    assert receipts.audit(tmp_path, SESSION)["status"] == "archive_pending"
    evidence = tmp_path / receipts.ARCHIVE / str(SESSION)
    (partial,) = evidence.glob("*/page-*.json")
    original = partial.read_bytes()

    (report,) = receipts.collect(tmp_path, due, History)
    assert report["status"] == "verified"
    assert partial.read_bytes() == original
    assert len(list(evidence.glob("*/request.json"))) == 2
    (attempt,) = report["matching_attempts"]
    assert attempt["attempt"] != partial.parent.name

    retained = evidence / attempt["attempt"] / "page-000000.json"
    record = json.loads(retained.read_bytes())
    retained.write_text(json.dumps({**record, "body_sha256": "different"}))
    assert receipts.audit(tmp_path, SESSION)["status"] == "no_matching_attempt"


def test_retry_after_tape_publication_records_the_later_retrieval_separately(
    tmp_path, due, monkeypatch
):
    publish = active.publish

    def interrupted(*_):
        raise OSError("manifest interrupted")

    monkeypatch.setattr(active, "publish", interrupted)
    with pytest.raises(OSError, match="manifest interrupted"):
        receipts.collect(tmp_path, due, History)
    path = tmp_path / active.ARCHIVE / str(SESSION) / "pages.gz"
    original = path.stat().st_ino

    monkeypatch.setattr(active, "publish", publish)
    (report,) = receipts.collect(tmp_path, due, History)
    assert path.stat().st_ino == original
    assert [item["tape_present_at_start"] for item in report["matching_attempts"]] == [False, True]


def test_byte_cap_retains_received_page_metadata_without_claiming_a_tape(
    tmp_path, due, monkeypatch
):
    monkeypatch.setattr(active, "LIMIT", 1)
    (report,) = receipts.collect(tmp_path, due, History)
    assert report["status"] == "exceeds_limit"
    assert list((tmp_path / receipts.ARCHIVE / str(SESSION)).glob("*/page-000000.json"))
    assert not (tmp_path / active.ARCHIVE / str(SESSION) / "pages.gz").exists()


@pytest.mark.parametrize(
    ("evidence", "expected"),
    [
        ("none", "1 unknown"),
        ("initial", "1 with a match from before publication"),
        ("later", "1 matched later only"),
        ("conflict", "1 unmatched"),
        ("invalid", "1 invalid"),
        ("invalid_transport", "1 invalid"),
    ],
)
def test_health_distinguishes_fetch_provenance_from_tape_integrity(
    tmp_path, due, capsys, evidence, expected
):
    if evidence == "initial":
        receipts.collect(tmp_path, due, History)
    else:
        active.collect(tmp_path, due, History)
    if evidence in {"later", "conflict", "invalid", "invalid_transport"}:
        manifest = tmp_path / active.ARCHIVE / str(SESSION) / "manifest.json"
        params = json.loads(manifest.read_bytes())["params"]
        client = receipts.ReceiptClient(tmp_path, History())
        list(client.pages("quotes", params))
        (path,) = (tmp_path / receipts.ARCHIVE / str(SESSION)).glob("*/page-000000.json")
        if evidence == "conflict":
            record = json.loads(path.read_bytes())
            path.write_text(json.dumps({**record, "body_sha256": "different"}))
        elif evidence == "invalid":
            path.write_text("invalid json")
        elif evidence == "invalid_transport":
            request = path.parent / "request.json"
            record = json.loads(request.read_bytes())
            request.write_text(json.dumps({**record, "transport": "unknown"}))

    status = health.archive_status(tmp_path, due)
    output = capsys.readouterr().out
    assert status["huber-account-active"] is True
    assert "Active intervals (optional): 1/1 verified" in output
    assert expected in output
    assert "Original market reception remains unknown." in output
