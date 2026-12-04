import json
import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sector_distributions as distributions  # noqa: E402
import check_sector_data_pilot as pilot  # noqa: E402


def test_coverage_pilot_archives_fixed_requests_and_replays_without_fetch(tmp_path):
    calls = []

    class Client:
        def pages(self, kind, params):
            calls.append((kind, params))
            if kind == "bars":
                bar = {"t": params["start"], "o": 24, "c": 25, "v": 10}
                batch = {"XLC": [bar]}
                if params["timeframe"] == "1Min":
                    batch["XLF"] = [bar, bar]
            elif kind == "quotes":
                quote = {"t": params["start"], "bp": 24, "ap": 25, "bs": 1, "as": 2}
                batch = {"XLC": [quote], "XLF": [quote, {**quote, "ap": 26}]}
                yield page(kind, params, batch, "next")
                params, batch = {**params, "page_token": "next"}, {}
            else:
                batch = {
                    "cash_dividends": [
                        {
                            "symbol": "XLC",
                            "ex_date": "2018-12-20",
                            "payable_date": "2018-12-19",
                            "process_date": "2018-12-21",
                        }
                    ]
                }
            yield page(kind, params, batch, None)

    def page(kind, params, batch, token):
        payload = {kind: batch, "next_page_token": token}
        return Page(json.dumps(payload).encode(), payload, params, "2026-12-04T05:00:00+00:00")

    root = tmp_path / "quarantine"
    report = pilot.audit(root, Client())
    assert pilot.audit(root) == report
    assert len(calls) == 10
    assert all(params["feed"] == "sip" for kind, params in calls if kind != "corporate_actions")
    assert tuple(report["formation"]["XLC"]) == (
        "2018-06-29",
        "2018-07-31",
        "2018-08-31",
        "2018-09-28",
        "2018-10-31",
        "2018-11-30",
        "2018-12-31",
    )
    assert set(report["formation"]["XLC"].values()) == {"present"}
    assert set(report["formation"]["XLF"].values()) == {"missing"}
    assert report["opening_session_date_et"] == "2019-01-02"
    assert report["opening_mark_utc"] == "2019-01-02T14:32:00+00:00"
    assert report["opening_bar"]["XLF"] == "duplicate"
    assert report["opening_quotes"]["XLC"]["status"] == "present"
    assert report["opening_quotes"]["XLF"]["status"] == "ambiguous"
    assert report["vendor_action_checks"]["XLC"] == {
        "cash_dividends": 1,
        "unknown_or_late_process_date": 1,
        "unusable_payable_date": 1,
    }

    path = root / "opening-quotes.json"
    saved = json.loads(path.read_bytes())
    saved["pages"].pop()
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="Incomplete or repeated pagination"):
        pilot.audit(root)


def test_quote_probe_uses_first_event_and_excludes_upper_boundary():
    mark = pd.Timestamp("2019-01-02T14:32:00Z")
    usable = {"bp": 24, "ap": 25, "bs": 1, "as": 2}
    outside = mark + pd.Timedelta(seconds=5)
    assert pilot.quote_status([(outside, usable)], mark) == {"status": "missing", "events": 0}
    rows = [(mark, {**usable, "bs": 0}), (mark + pd.Timedelta(seconds=1), usable)]
    assert pilot.quote_status(rows, mark)["status"] == "unusable"
    with pytest.raises(ValueError, match="outside its request"):
        pilot.quote_status([(outside + pd.Timedelta(nanoseconds=1), usable)], mark)


def test_pilot_does_not_follow_holdout_alias(tmp_path):
    root = tmp_path / "quarantine"
    root.mkdir()
    (root / "2018-06-29.json").symlink_to(tmp_path / "holdout" / "snapshot.json")
    with pytest.raises(ValueError, match="Restricted dataset path"):
        pilot.audit(root)


def test_issuer_reconciliation_distinguishes_presence_from_exact_amounts():
    vendor = [
        {"ex_date": "2018-06-15", "rate": ".1"},
        {"ex_date": "2018-09-21", "rate": ".202737"},
        {"ex_date": "2018-11-30", "rate": ".15"},
    ]
    issuer = {
        "2018-09-21": ("2018-09-26", Decimal(".202737")),
        "2018-11-30": ("2018-12-05", Decimal(".15") + Decimal(".000001")),
        "2018-12-21": ("2018-12-27", Decimal(".30")),
    }
    report = distributions.reconcile(vendor, issuer)
    assert report["issuer_only"] == ["2018-12-21"]
    assert report["vendor_only"] == ["2018-06-15"]
    assert report["matched_dates"] == [
        {"ex_date": "2018-09-21", "issuer_payable_date": "2018-09-26", "exact_amount_match": True},
        {"ex_date": "2018-11-30", "issuer_payable_date": "2018-12-05", "exact_amount_match": False},
    ]
    with pytest.raises(ValueError, match="Ambiguous or invalid vendor distribution"):
        distributions.reconcile([*vendor, vendor[0]], issuer)


def test_issuer_archive_preserves_cash_components(tmp_path, monkeypatch):
    path = tmp_path / "XLC.json"
    payload = [
        {
            "exDate": "12/21/2018",
            "payableDate": "12/27/2018",
            "dividend": "0.10",
            "shortTeamCapital": "-",
            "longTeamCapital": "0.03",
        }
    ]

    class Response:
        content = json.dumps(payload).encode()

        def raise_for_status(self):
            pass

    monkeypatch.setattr(distributions.requests, "get", lambda *_args, **_kwargs: Response())
    expected = {"2018-12-21": ("2018-12-27", Decimal(".13"))}
    assert distributions.issuer_payments("XLC", path, fetch=True) == expected
    assert distributions.issuer_payments("XLC", path, fetch=False) == expected

    saved = json.loads(path.read_bytes())
    saved["sha256"] = "0" * 64
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="Changed issuer history"):
        distributions.issuer_payments("XLC", path, fetch=False)
