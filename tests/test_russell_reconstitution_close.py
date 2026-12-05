import base64
import json
import sys
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_russell_reconstitution as readout  # noqa: E402
import observe_iwm_reconstitution_holdings as holdings  # noqa: E402
import observe_russell_reconstitution_close as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402

DECEMBER_11 = date(2026, 12, 11)


def encoded(payload):
    raw = json.dumps(payload).encode()
    return base64.b64encode(raw).decode(), sha256(raw).hexdigest()


def holdings_response(timing, isins, *, returned_date=None):
    date_label = returned_date or timing["requested_holdings_date_et"]
    fields = {
        "asOfDate": int(date_label.replace("-", "")),
        "assetClass": ["Equity"] * len(isins),
        "isin": isins,
        "cusip": [None] * len(isins),
        "ticker": [None] * len(isins),
        "unitsHeld": [1] * len(isins),
    }
    data = {"dataPointsByNameMap": {key: {"value": value} for key, value in fields.items()}}
    component = {"containersByNameMap": {"all": data}}
    body, digest = encoded(
        {
            "productId": "239710",
            "fundName": holdings.FUND,
            "componentsByNameMap": {"holdings": component},
        }
    )
    requested = holdings.stamp(timing["launch_at_utc"])
    return {
        "url": timing["source_url"],
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": (requested + timedelta(seconds=1)).isoformat(),
        "http_status": 200,
        "error": None,
        "body_sha256": digest,
        "body": body,
    }


def test_iwm_holdings_comparisons_wait_for_exact_dates_published_before_open(tmp_path, monkeypatch):
    opening_days = holdings.DATES
    clocks = [holdings.plan(day) for day in opening_days]
    assert [clock["requested_holdings_date_et"] for clock in clocks] == [
        "2026-12-09",
        "2026-12-10",
        "2026-12-11",
    ]
    first, second, third = clocks
    common, before_only, after_only = "US0000000001", "US0000000002", "US0000000003"
    for day, clock, isins, delay in zip(
        opening_days,
        clocks,
        ([common, before_only], [common, after_only], [common]),
        (timedelta(seconds=2), timedelta(seconds=2), timedelta(minutes=1)),
        strict=True,
    ):
        published = holdings.stamp(clock["launch_at_utc"]) + delay
        monkeypatch.setattr(publication, "now_utc", lambda published=published: published)
        publication.publish_timed_report(
            holdings.path_for(tmp_path, day),
            {"timing": clock, "source": holdings_response(clock, isins)},
        )
    prior = holdings.stamp(second["launch_at_utc"]) + timedelta(seconds=1, microseconds=999_999)
    assert holdings.audit(tmp_path, prior)["comparisons"]["preceding_session"]["status"] == (
        "awaiting_exact_dated_holdings"
    )
    at_publication = holdings.audit(tmp_path, prior + timedelta(microseconds=1))["comparisons"]
    assert at_publication["preceding_session"] == {
        "opening_sessions_et": [first["session_date_et"], second["session_date_et"]],
        "status": "compared_disclosed_equity_isins",
        "common_isins": 1,
        "only_in_earlier_holdings": 1,
        "only_in_later_holdings": 1,
        "duplicate_isins_excluded": 0,
    }
    after = holdings.audit(tmp_path, holdings.stamp(third["receipt_due_utc"]))
    assert after["slots"][third["session_date_et"]]["status"] == "publication_at_or_after_open"
    assert after["comparisons"]["reconstitution_session"]["status"] == (
        "awaiting_exact_dated_holdings"
    )


def test_iwm_holdings_never_substitutes_another_date_or_matches_ambiguous_isins():
    timing = holdings.plan(DECEMBER_11)
    expected = date.fromisoformat(timing["requested_holdings_date_et"])
    latest = holdings.stamp(timing["receipt_due_utc"])
    common, duplicate = "US0000000001", "US0000000002"
    stale = holdings_response(timing, [common], returned_date="2026-12-09")
    summary, ids = holdings.inspect_source(stale, expected, latest)
    assert summary["status"] == "requested_holdings_date_unavailable" and ids is None
    good = holdings_response(timing, [common, duplicate, duplicate, None])
    summary, ids = holdings.inspect_source(good, expected, latest)
    assert summary["equity_rows_without_isin"] == 1
    assert summary["equity_rows_with_duplicate_isin"] == 2
    assert holdings.compare(ids, Counter([common, duplicate])) == {
        "status": "compared_disclosed_equity_isins",
        "common_isins": 1,
        "only_in_earlier_holdings": 0,
        "only_in_later_holdings": 0,
        "duplicate_isins_excluded": 1,
    }


def test_russell_checks_three_distinct_clocks_on_both_sessions(tmp_path):
    for day in observer.DATES:
        timings = [observer.plan(day, name) for name in observer.CHECKPOINTS]
        assert [row["launch_at_utc"][11:19] for row in timings] == [
            "20:49:00",
            "20:59:00",
            "21:20:00",
        ]
        for checkpoint, timing in zip(observer.CHECKPOINTS, timings, strict=True):
            assert observer.due_slot(observer.stamp(timing["launch_at_utc"])) == (day, checkpoint)
            assert observer.due_slot(observer.stamp(timing["request_end_exclusive_utc"])) is None
    before = observer.stamp("2026-12-10T20:40:00Z")
    assert all(
        row["status"] == "pending" for row in observer.audit(tmp_path, before)["slots"].values()
    )


def test_russell_quote_batch_respects_cutoff_and_keeps_symbol_states_separate(
    tmp_path, monkeypatch
):
    checkpoint = "before_broker_reference"
    timing = observer.plan(DECEMBER_11, checkpoint)
    started = observer.stamp(timing["request_not_before_utc"])
    cutoff = observer.stamp(timing["receipt_due_utc"])
    published = cutoff - timedelta(microseconds=1)
    quotes = {
        "IWM": {"t": started.isoformat(), "bp": 100, "ap": 100.01, "bs": 1, "as": 1},
        "SPY": {"t": started.isoformat(), "bp": 100, "ap": 0, "bs": 1, "as": 0},
    }
    body, digest = encoded({"quotes": quotes})
    packet = {
        "timing": timing,
        "started_at_utc": started.isoformat(),
        "source": {
            "url": observer.QUOTE_URL,
            "body": body,
            "body_sha256": digest,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": (started + timedelta(seconds=1)).isoformat(),
            "http_status": 200,
            "error": None,
        },
    }
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    publication.publish_timed_report(observer.path_for(tmp_path, DECEMBER_11, checkpoint), packet)
    key = f"{DECEMBER_11}:{checkpoint}"
    before = observer.audit(tmp_path, published - timedelta(microseconds=1))["slots"][key]
    assert before["status"] == "pending"
    available = observer.audit(tmp_path, published)["slots"][key]
    assert available["symbols"]["IWM"]["status"] == "two_sided"
    assert available["symbols"]["IWM"]["age_at_cutoff_ns"] == 15_000_000_000
    assert available["symbols"]["SPY"]["status"] == "unusable_quote"
    assert observer.inspect(packet, timing, cutoff)["status"] == "publication_at_or_after_cutoff"


def test_russell_sip_auction_does_not_substitute_the_official_close_for_a_trade():
    _, close = observer.session_clocks(DECEMBER_11)
    started = close + timedelta(minutes=20)
    parameters = observer.auction_cohort(close)
    official = {"x": "P", "c": "M", "p": 100.01, "s": 100, "t": close.isoformat()}
    body, digest = encoded(
        {
            "next_page_token": None,
            "auctions": {
                "IWM": [{"d": str(DECEMBER_11), "c": [official]}],
                "SPY": [{"d": str(DECEMBER_11), "c": [{**official, "c": "6"}]}],
            },
        }
    )
    page = {
        "url": f"{observer.AUCTION_URL}?{urlencode(parameters)}",
        "body": body,
        "body_sha256": digest,
        "http_status": 200,
        "error": None,
        "requested_at_utc": started.isoformat(),
        "received_at_utc": (started + timedelta(seconds=1)).isoformat(),
    }
    published = started + timedelta(seconds=2)
    result = observer.auction_evidence([page], DECEMBER_11, close, started, published)
    assert result["symbols"]["IWM"] == {"closing_trade": [], "official_close": [close.isoformat()]}
    assert result["symbols"]["SPY"] == {"closing_trade": [close.isoformat()], "official_close": []}
    page["body"], page["body_sha256"] = encoded({"next_page_token": "more", "auctions": {}})
    with pytest.raises(ValueError, match="Incomplete closing-auction pagination"):
        observer.auction_evidence([page], DECEMBER_11, close, started, published)


def test_russell_readout_compares_only_clock_matched_quotes_and_keeps_sip_separate(
    tmp_path, monkeypatch
):
    preceding = next(iter(observer.DATES))
    publisher_received = observer.stamp("2026-12-05T15:54:25Z")
    directory = tmp_path / readout.PUBLISHER
    directory.mkdir(parents=True)
    sources = {}

    def response(url, payload, started):
        body, digest = encoded(payload)
        return {
            "url": url,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": (started + timedelta(seconds=1)).isoformat(),
            "http_status": 200,
            "error": None,
            "body": body,
            "body_sha256": digest,
        }

    for name in readout.NOTICE_SOURCES:
        page = response(
            f"https://example.test/{name}", {}, publisher_received - timedelta(seconds=1)
        )
        raw = json.dumps(page).encode()
        (directory / f"{name}.json").write_bytes(raw)
        sources[name] = {
            **{field: page[field] for field in ("url", "body_sha256", "received_at_utc")},
            "receipt_sha256": sha256(raw).hexdigest(),
        }
    summary = json.dumps({"sources": sources}).encode()
    (directory / "summary.json").write_bytes(summary)
    monkeypatch.setattr(observer, "PUBLISHER_SHA256", sha256(summary).hexdigest())
    before_publication = publisher_received - timedelta(microseconds=1)
    assert readout.audit(tmp_path, before_publication)["publisher"] == {"status": "pending"}

    def publish(day, checkpoint, payload):
        timing = observer.plan(day, checkpoint)
        started = observer.stamp(timing["request_not_before_utc"])
        due = observer.stamp(timing["receipt_due_utc"])
        if checkpoint == "delayed_sip_auction":
            close = observer.stamp(timing["session_close_utc"])
            url = f"{observer.AUCTION_URL}?{urlencode(observer.auction_cohort(close))}"
            source = [response(url, payload, started)]
            available = due + timedelta(microseconds=1)
        else:
            quotes = {
                symbol: {"t": started.isoformat(), "bp": 100, "ap": ask, "bs": 1, "as": 1}
                for symbol, ask in zip(observer.SYMBOLS, payload, strict=True)
            }
            source = response(observer.QUOTE_URL, {"quotes": quotes}, started)
            available = due - timedelta(microseconds=1)
        monkeypatch.setattr(publication, "now_utc", lambda: available)
        publication.publish_timed_report(
            observer.path_for(tmp_path, day, checkpoint),
            {"timing": timing, "started_at_utc": started.isoformat(), "source": source},
        )
        return available

    first, freeze, auction = observer.CHECKPOINTS
    publish(preceding, first, (100.01, 100.02))
    second_quote = publish(DECEMBER_11, first, (100.03, 100.04))
    publish(preceding, freeze, (100.05, 100.06))
    publish(DECEMBER_11, freeze, (100.07, 0))
    _, close = observer.session_clocks(DECEMBER_11)
    official = {"x": "P", "c": "M", "p": 100, "s": 100, "t": close.isoformat()}
    later = publish(
        DECEMBER_11,
        auction,
        {"auctions": {"IWM": [{"d": str(DECEMBER_11), "c": [official]}]}, "next_page_token": None},
    )

    unseen = readout.audit(tmp_path, second_quote - timedelta(microseconds=1))
    assert (
        unseen["iex_quote_comparisons"][first]["symbol_comparisons"]["IWM"]["status"] == "pending"
    )
    verified = readout.audit(tmp_path, later)
    assert verified["publisher"]["status"] == "verified_russell_3000_notices_and_calendar"
    first_pair, freeze_pair = (verified["iex_quote_comparisons"][key] for key in (first, freeze))
    assert Decimal(first_pair["iwm_minus_spy_spread_change_bps"]) == Decimal("0.0002")
    assert first_pair["symbol_comparisons"]["IWM"]["quote_age_change_ns"] == 0
    assert freeze_pair["symbol_comparisons"]["IWM"]["status"] == "compared"
    assert freeze_pair["symbol_comparisons"]["SPY"]["status"] == "quote_pair_unavailable"
    assert freeze_pair["iwm_minus_spy_spread_change_bps"] is None
    sip = verified["delayed_sip_auction"]["sessions"]["reconstitution_session"]
    assert sip["published_by_receipt_due"] is False
    assert sip["symbols"]["IWM"] == {"closing_trade": [], "official_close": [close.isoformat()]}
    assert verified["iwm_dated_holdings"]["slots"]["2026-12-14"]["status"] == "pending"

    (directory / "additions.json").write_text("{}")
    tampered = readout.audit(tmp_path, later)
    assert tampered["publisher"]["status"] == "unverifiable"
    assert tampered["iex_quote_comparisons"] == verified["iex_quote_comparisons"]
