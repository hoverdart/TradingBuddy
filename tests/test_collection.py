import gzip
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import requests

import tradingbuddy.data.alpaca as alpaca
import tradingbuddy.data.alpaca_receipts as receipts
from tradingbuddy.config import read_config
from tradingbuddy.data.alpaca import (
    Credentials,
    FetchError,
    HistoricalClient,
    MissingCredentials,
    Page,
)
from tradingbuddy.data.calendar import collection_window, expected_minutes, sampled_sessions
from tradingbuddy.data.collect import bar_parameters, collect, entitlement_probe, read_snapshot
from tradingbuddy.data.snapshots import fetch_snapshot, normalize, verify_snapshot, write_json


class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def response(payload, status=200, headers=None):
    return SimpleNamespace(
        content=json.dumps(payload).encode(), status_code=status, headers=headers or {}
    )


def bar(ts="2026-09-25T13:30:00Z"):
    return {"t": ts, "o": 100, "h": 101, "l": 99, "c": 100, "v": 1000}


def client(responses, sleeps=None):
    session = Session(responses)
    return HistoricalClient(
        Credentials("fake-key", "fake-secret"),
        session=session,
        sleep=(sleeps if sleeps is not None else []).append,
    ), session


def test_credentials_missing_before_network(monkeypatch):
    monkeypatch.delenv("ALPACA_API_KEY", raising=False)
    monkeypatch.delenv("ALPACA_SECRET_KEY", raising=False)
    with pytest.raises(MissingCredentials, match="ALPACA_API_KEY"):
        Credentials.from_environment()
    assert "fake" not in repr(Credentials("fake", "fake"))


def test_raw_pagination_and_immutable_refetch(tmp_path):
    payloads = [
        response({"bars": {"TEST": [bar()]}, "next_page_token": "page2"}),
        response({"bars": {"TEST": [bar("2026-09-25T13:31:00Z")]}, "next_page_token": None}),
    ]
    api, session = client(payloads * 2)
    root = tmp_path / "quarantine"
    params = bar_parameters("TEST", "iex", "2026-09-25", "2026-09-25")
    first = fetch_snapshot(api, root, "bars", params)
    before = (first / "manifest.json").read_bytes()
    second = fetch_snapshot(api, root, "bars", params)
    assert first != second
    assert (first / "manifest.json").read_bytes() == before
    assert (first / "raw/000000.json").read_bytes() == payloads[0].content
    assert session.calls[1][1]["params"]["page_token"] == "page2"
    manifest = verify_snapshot(first)
    assert manifest["record_count"] == 2
    assert len(manifest["checksums"]) == 4
    frame = read_snapshot(first)
    assert frame.available_at.iloc[0] == frame.bar_end.iloc[0]
    assert frame.received_time.isna().all()
    (first / "raw/000000.json").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        verify_snapshot(first)


@pytest.mark.parametrize(
    "status,message,fallback",
    [
        (403, "subscription does not permit querying recent SIP data", True),
        (401, "authentication failed", False),
        (403, "forbidden", False),
        (500, "internal", False),
    ],
)
def test_entitlement_fallback_only_confirmed_refusal(tmp_path, status, message, fallback):
    api, _ = client([response({"message": message}, status)] * 5)
    if fallback:
        result = entitlement_probe(api, tmp_path / "quarantine", "2026-09-25")
        assert result["research_feed"] == "iex"
    else:
        with pytest.raises(FetchError):
            entitlement_probe(api, tmp_path / "quarantine", "2026-09-25")
    manifest = json.loads(next(tmp_path.rglob("manifest.json")).read_text())
    assert manifest["status"] == "incomplete"


def test_empty_probe_inconclusive(tmp_path):
    api, _ = client([response({"bars": {}, "next_page_token": None})])
    with pytest.raises(ValueError, match="inconclusive"):
        entitlement_probe(api, tmp_path / "quarantine", "2026-09-25")


def test_rate_limits_and_transport_retries():
    sleeps = []
    api, session = client(
        [
            requests.Timeout(),
            requests.exceptions.ChunkedEncodingError(),
            response({}, 429, {"Retry-After": "2"}),
            response({"bars": {}}),
        ],
        sleeps,
    )
    assert api.get("bars", {}).payload == {"bars": {}}
    assert len(session.calls) == 4 and 2 in sleeps
    assert all(call[0].startswith("https://data.alpaca.markets/") for call in session.calls)
    assert all(call[1]["allow_redirects"] is False for call in session.calls)


def test_successful_body_receipt_precedes_rate_limit_wait_and_preserves_page_order(monkeypatch):
    start = datetime(2026, 12, 7, 15, 59, 58, tzinfo=UTC)

    class Clock:
        current = start

        @classmethod
        def now(cls, tz):
            return cls.current.astimezone(tz)

        @classmethod
        def sleep(cls, seconds):
            cls.current += timedelta(seconds=seconds)

    reset = start + timedelta(seconds=4)
    first = response(
        {"quotes": {}, "next_page_token": "page2"},
        headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(reset.timestamp())},
    )
    second = response({"quotes": {}, "next_page_token": None})
    session = Session([first, second])
    monkeypatch.setattr(alpaca, "datetime", Clock)
    monkeypatch.setattr(alpaca.time, "time", lambda: Clock.current.timestamp())
    monkeypatch.setattr(receipts, "datetime", Clock)
    api = receipts.HistoricalReceiptClient(
        Credentials("fake-key", "fake-secret"), session=session, sleep=Clock.sleep
    )

    received, following = api.pages("quotes", {"symbols": "XLF", "feed": "iex"})
    assert datetime.fromisoformat(received.response_received_at) == start + timedelta(seconds=0.35)
    assert datetime.fromisoformat(received.retrieved_at) == reset
    assert following.response_received_at == following.retrieved_at
    assert datetime.fromisoformat(following.retrieved_at) == reset + timedelta(seconds=0.35)
    assert received.body == first.content and following.body == second.content
    assert session.calls[1][1]["params"]["page_token"] == "page2"


def test_quote_archive_preserves_raw_response_and_continuation(tmp_path):
    quote = {"t": "2026-09-25T14:00:00Z", "bp": 99.99, "ap": 100.01, "bs": 1, "as": 1}
    first = response({"quotes": {"TEST": [quote]}, "next_page_token": "page2"})
    second = response({"quotes": {"TEST": []}, "next_page_token": None})
    api, session = client([first, requests.exceptions.ChunkedEncodingError(), second])
    params = bar_parameters("TEST", "iex", "2026-09-25", "2026-09-25")
    params.pop("adjustment")
    params.pop("timeframe")
    root = fetch_snapshot(api, tmp_path / "quarantine", "quotes", params)
    manifest = verify_snapshot(root)
    saved = root / manifest["pages"][0]["raw_file"]
    assert gzip.decompress(saved.read_bytes()) == first.content
    assert read_snapshot(root).vendor_response_hash.tolist() == [
        hashlib.sha256(first.content).hexdigest()
    ]
    assert [call[1]["params"].get("page_token") for call in session.calls] == [
        None,
        "page2",
        "page2",
    ]
    saved.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        verify_snapshot(root)


def test_retry_exhaustion_and_error_redaction():
    api, _ = client([requests.Timeout()] * 5)
    with pytest.raises(FetchError, match="exhausted"):
        api.get("bars", {})
    api, _ = client([response({"message": "fake-key fake-secret"}, 401)])
    with pytest.raises(FetchError) as failure:
        api.get("bars", {})
    assert "fake" not in str(failure.value)


def test_repeated_page_token_marks_incomplete(tmp_path):
    api, _ = client([response({"bars": {"TEST": [bar()]}, "next_page_token": "repeat"})] * 2)
    with pytest.raises(FetchError, match="repeated"):
        fetch_snapshot(
            api,
            tmp_path / "quarantine",
            "bars",
            bar_parameters("TEST", "iex", "2026-09-25", "2026-09-25"),
        )
    with pytest.raises(ValueError, match="Incomplete"):
        verify_snapshot(next((tmp_path / "quarantine").iterdir()))


def test_unknown_endpoint_rejected():
    api, session = client([])
    with pytest.raises(ValueError):
        api.get("orders", {})
    assert not session.calls


def test_calendar_window_and_sampling():
    assert len(expected_minutes("2026-11-27", "2026-11-27")) == 210
    assert len(expected_minutes("2026-11-26", "2026-11-26")) == 0
    start, end = collection_window(datetime(2026, 9, 28, 13, tzinfo=UTC))
    assert end == "2026-09-25"
    assert start == "2024-09-25"
    assert sampled_sessions("2026-09-21", "2026-10-02") == ["2026-09-21", "2026-09-28"]


def test_unknown_corporate_action_fields_preserved():
    payload = {
        "corporate_actions": {
            "capital_gains_distributions": [{"symbol": "TEST", "new_field": "keep"}]
        }
    }
    page = Page(json.dumps(payload).encode(), payload, {}, "2026-09-28T00:00:00Z")
    frame = normalize(page, "corporate_actions", "TEST", "not_applicable", "not_applicable")
    assert json.loads(frame.iloc[0].action_json)["new_field"] == "keep"


class SyntheticAPI:
    """Deterministic full-window mocked API; no network or trading calls."""

    def __init__(self, deny_sip=False):
        self.deny_sip = deny_sip
        self.calls = []

    def pages(self, kind, params):
        self.calls.append((kind, params))
        if self.deny_sip and params.get("feed") == "sip":
            raise FetchError(403, "test", "subscription missing")
        symbol = params["symbols"]
        start, end = params["start"][:10], params["end"][:10]
        if kind == "bars":
            minutes = expected_minutes(start, end)
            minutes = minutes[
                (minutes >= pd.Timestamp(params["start"]))
                & (minutes <= pd.Timestamp(params["end"]))
            ]
            payload = {"bars": {symbol: [bar(ts.isoformat()) for ts in minutes]}}
        elif kind == "quotes":
            payload = {
                "quotes": {
                    symbol: [
                        {
                            "t": f"{start}T14:00:00Z",
                            "bp": 99.995,
                            "ap": 100.005,
                            "bs": 100,
                            "as": 100,
                        }
                    ]
                }
            }
        else:
            payload = {"corporate_actions": {}}
        payload["next_page_token"] = None
        yield Page(json.dumps(payload).encode(), payload, params, "2026-09-28T00:00:00Z")


@pytest.mark.parametrize("fallback", [False, True])
def test_end_to_end_mocked_collection(tmp_path, monkeypatch, fallback):
    import tradingbuddy.data.collect as module

    monkeypatch.setattr(
        module, "collection_window", lambda now, months: ("2026-09-14", "2026-09-25")
    )
    config = read_config(Path("configs/instrument_screen_v0.yaml"))
    config["candidates"] = ["TEST"]
    config["context"] = ["SPY"]
    before = Path("configs/experiment_v0.yaml").read_bytes()
    api = SyntheticAPI(deny_sip=fallback)
    path = collect(api, tmp_path / "data", config, now=datetime(2026, 9, 28, tzinfo=UTC))
    report = json.loads((path / "collection_report.json").read_text())
    assert report["status"] == "collected_proposals_require_review"
    assert report["proposed_splits"]["status"] == "provisional"
    assert report["screen"]["proposed_symbol"] is None  # Listing evidence remains unknown.
    assert report["screen"]["status"] == "incomplete_evidence"
    assert Path("configs/experiment_v0.yaml").read_bytes() == before
    assert not (tmp_path / "data/holdout").exists()
    bars = [(kind, params) for kind, params in api.calls if kind == "bars"]
    assert len(bars) == 1 + 2 * 3 * (1 if fallback else 2)
    assert report["quality"]["TEST/iex/raw"]["coverage_fraction"] == 1
    if fallback:
        manifests = [verify_snapshot(Path(value)) for value in report["snapshots"]]
        assert all(
            set(item["roles"]) == {"research", "iex_comparison"}
            for item in manifests
            if item["kind"] == "bars"
        )


def test_unregistered_normalized_page_is_rejected(tmp_path):
    api, _ = client([response({"bars": {"TEST": [bar()]}})])
    root = fetch_snapshot(
        api,
        tmp_path / "quarantine",
        "bars",
        bar_parameters("TEST", "iex", "2026-09-25", "2026-09-25"),
    )
    pd.DataFrame().to_parquet(root / "normalized/extra.parquet")
    with pytest.raises(ValueError, match="Unregistered"):
        verify_snapshot(root)


def test_quote_mixed_feed_is_rejected(tmp_path):
    from tradingbuddy.data.screen import quote_spread_summary

    payload = {
        "quotes": {
            "TEST": [{"t": "2026-09-25T14:00:00Z", "bp": 100, "ap": 100.01, "bs": 1, "as": 1}]
        }
    }
    page = Page(json.dumps(payload).encode(), payload, {}, "2026-09-28T00:00:00Z")
    paths = []
    for feed in ("iex", "sip"):
        path = tmp_path / f"{feed}.parquet"
        normalize(page, "quotes", "TEST", feed, "not_applicable").to_parquet(path)
        paths.append(path)
    with pytest.raises(ValueError, match="Mixed"):
        quote_spread_summary(paths, "2026-09-25", "2026-09-25", ["2026-09-25"])


def test_collection_with_listing_evidence_proposes_without_freezing(tmp_path, monkeypatch):
    import tradingbuddy.data.collect as module

    monkeypatch.setattr(
        module, "collection_window", lambda now, months: ("2026-09-14", "2026-09-25")
    )
    config = read_config(Path("configs/instrument_screen_v0.yaml"))
    config["candidates"], config["context"] = ["TEST"], []
    evidence = {
        "TEST": dict(
            source_url="https://example.org/synthetic",
            checked_at="2026-09-28",
            continuous_listing_from="2026-09-14",
            continuous_listing_through="2026-09-25",
            continuous_listing=True,
            no_pending_structural_changes=True,
        )
    }
    root = collect(
        SyntheticAPI(),
        tmp_path / "data",
        config,
        now=datetime(2026, 9, 28, tzinfo=UTC),
        evidence=evidence,
    )
    report = json.loads((root / "collection_report.json").read_text())
    assert report["screen"]["proposed_symbol"] == "TEST"
    assert "| TEST |" in (root / "collection_report.md").read_text()


def test_interrupted_collection_reuses_complete_snapshots(tmp_path, monkeypatch):
    import tradingbuddy.data.collect as module

    monkeypatch.setattr(
        module, "collection_window", lambda now, months: ("2026-09-14", "2026-09-25")
    )
    config = read_config(Path("configs/instrument_screen_v0.yaml"))
    config["candidates"], config["context"] = ["TEST"], ["SPY"]
    now = datetime(2026, 9, 28, tzinfo=UTC)
    root = collect(SyntheticAPI(), tmp_path / "data", config, now=now)
    saved_bar = next(root.glob("bars-TEST-*/manifest.json"))
    original = saved_bar.read_bytes()
    quote_count = len(list(root.glob("quotes-TEST-*/manifest.json")))
    broken_quote = next(root.glob("quotes-TEST-*/manifest.json"))
    broken_quote.write_text(
        broken_quote.read_text().replace('"status": "complete"', '"status": "incomplete"')
    )
    (root / "collection_report.json").unlink()
    (root / "collection_report.md").unlink()
    api = SyntheticAPI()
    resumed = collect(
        api,
        tmp_path / "data",
        config,
        now=datetime(2026, 11, 21, tzinfo=UTC),
        resume_root=root,
    )
    assert resumed == root
    assert saved_bar.read_bytes() == original
    assert [kind for kind, _ in api.calls] == ["corporate_actions", "corporate_actions", "quotes"]
    report = json.loads((root / "collection_report.json").read_text())
    assert report["resumed_from"] == str(root)
    assert report["quality"]["TEST/sip/splits"]["adjustment_as_of"] == "2026-09-27"
    assert len(list(root.glob("quotes-TEST-*/manifest.json"))) == quote_count + 1


def test_write_json_publishes_only_complete_new_files(tmp_path):
    result = tmp_path / "result.json"
    with pytest.raises(ValueError):
        write_json(result, {"valid": 1, "invalid": float("nan")})
    assert list(tmp_path.iterdir()) == []

    write_json(result, {"value": 1})
    original = result.read_bytes()
    with pytest.raises(FileExistsError):
        write_json(result, {"value": 2})
    assert result.read_bytes() == original
    assert list(tmp_path.iterdir()) == [result]
