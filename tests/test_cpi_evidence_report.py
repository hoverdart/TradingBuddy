import base64
import importlib
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path


def test_cpi_report_admits_complete_snapshots_and_flags_conflicts_by_field(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    reporter = importlib.import_module("report_cpi_evidence")
    publication = importlib.import_module("opening_receipt_publication")
    observer = reporter.observer
    root = tmp_path.resolve()
    folder = root / observer.ARCHIVE / "scheduled" / str(observer.RELEASE_DAY)
    baseline_levels = dict.fromkeys(observer.MONTHS[:-1], "100.000")
    baseline = {
        "sha256": "test-baseline",
        "available_at_utc": (observer.RELEASE - timedelta(days=1)).isoformat(),
        "levels": {series: baseline_levels for series in observer.SERIES},
    }
    monkeypatch.setattr(observer, "load_baseline", lambda *_: baseline)

    def publish_slot(name, latest):
        start = observer.SLOTS[name]
        received = start + timedelta(seconds=1)
        available = start + timedelta(seconds=2)
        sources = dict(zip(observer.SOURCES.values(), observer.SERIES, strict=True))

        def request(url, *, headers):
            series = sources[url]
            levels = dict(baseline_levels)
            if latest[series] is not None:
                levels[observer.REFERENCE_MONTH] = latest[series]
            result = {
                "status": "REQUEST_SUCCEEDED",
                "Results": {
                    "series": [
                        {
                            "seriesID": observer.SERIES[series],
                            "data": [
                                {"year": "2026", "period": f"M{month[-2:]}", "value": value}
                                for month, value in levels.items()
                            ],
                        }
                    ]
                },
            }
            body = json.dumps(result).encode()
            return {
                "url": url,
                "requested_at_utc": received.isoformat(),
                "received_at_utc": received.isoformat(),
                "http_status": 200,
                "error": None,
                "body_sha256": sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode(),
            }

        target = folder / name
        reporter.receipts.capture(target, observer.SOURCES, start, request)
        row = observer.reconstruct(target, start, baseline)
        monkeypatch.setattr(publication, "now_utc", lambda: available)
        publication.publish_timed_report(target / "observation.json", row)
        return available

    def read(cutoff):
        return reporter.report(root, observer.REFERENCE_MONTH, cutoff)

    indexes = {"core": "100.200", "goods": "99.900", "services": "100.141"}
    incomplete = publish_slot("scheduled-release", {**indexes, "services": None})
    before_complete = read(incomplete)
    assert before_complete["attempts"]["scheduled-release"]["status"] == "unverified_edition"
    assert before_complete["sources"] == {}

    first = publish_slot("plus-1m", indexes)
    before = read(first - timedelta(microseconds=1))
    assert before["sources"] == {} and before["coverage"] == "not_observed"
    complete = read(first)
    november = complete["claims"]["services"]["2026-11"]
    assert november["index_level"]["value"] == "100.141"
    assert november["monthly_change_percent"]["value"] == "0.1"
    source = complete["sources"]["plus-1m-services"]
    assert source["available_at_utc"] == first.isoformat()
    assert (
        source["receipt_sha256"]
        == sha256((folder / "plus-1m" / "services.receipt.json").read_bytes()).hexdigest()
    )
    assert source["fields"]["2026-11"]["monthly_change_percent"]["inputs"] == {
        "beginning_month": "2026-10",
        "beginning_index": "100.000",
        "ending_index": "100.141",
    }

    second = publish_slot("plus-6m", {**indexes, "services": "100.143"})
    broken = publish_slot("plus-15m", indexes)
    (folder / "plus-15m" / "observation.json").write_text("{}")
    assert len(read(second)["sources"]) == 6
    observed = read(broken)
    assert observed["attempts"]["plus-15m"]["status"] == "invalid_archive"
    conflicting = observed["claims"]["services"]["2026-11"]
    assert conflicting["index_level"] == {
        "status": "conflict",
        "value": None,
        "cited_values": {"plus-1m-services": "100.141", "plus-6m-services": "100.143"},
    }
    assert conflicting["monthly_change_percent"]["value"] == "0.1"
    assert observed["claims"]["goods"]["2026-11"]["monthly_change_percent"]["value"] == "-0.1"
    summary = reporter.markdown(observed)
    assert "**Index level conflict.**" in summary
    assert "[plus-6m-services](#plus-6m-services) 100.143" in summary

    claim_verifier = importlib.import_module("verify_release_claim")

    def check(at, expected, citations, field="index_level"):
        return claim_verifier.review(
            root,
            observer.REFERENCE_MONTH,
            at,
            field,
            expected,
            citations,
            cpi_series="services",
            month=observer.REFERENCE_MONTH,
        )

    index = "2026-11/plus-1m-services#services/2026-11/index_level"
    wrong_series_id = "2026-11/plus-1m-core#core/2026-11/index_level"
    pending = check(first - timedelta(microseconds=1), "100.141", (index,))
    assert pending["status"] == "insufficient" and pending["evidence"] == []
    assert pending["citation_check"]["unrelated_or_unavailable"] == [index]
    wrong_series = check(first, "100.141", (wrong_series_id,))
    assert wrong_series["status"] == "supported"
    assert wrong_series["citation_check"] == {
        "matches": False,
        "unrelated_or_unavailable": [wrong_series_id],
        "missing": [index],
    }
    conflict = check(second, "100.141", (index, index.replace("plus-1m", "plus-6m")))
    assert conflict["status"] == "conflict" and conflict["observed_value"] is None
    rate = index.replace("index_level", "monthly_change_percent")
    wrong_field = check(first, "0.10", (index,), "monthly_change_percent")
    assert wrong_field["citation_check"]["unrelated_or_unavailable"] == [index]
    exact = check(
        second, "0.10", (rate, rate.replace("plus-1m", "plus-6m")), "monthly_change_percent"
    )
    assert exact["status"] == "supported" and exact["citation_check"]["matches"]
    assert exact["evidence"][1]["field_path"] == ["fields", "2026-11", "monthly_change_percent"]
    assert exact["evidence"][1]["inputs"]["ending_index"] == "100.143"
