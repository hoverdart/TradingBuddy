import gzip
import hashlib
import json
import struct
import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.resting_account import run

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect_huber_active as active  # noqa: E402
import huber_account as huber  # noqa: E402

D = Decimal


def bars(cal, price=50.0):
    pieces = []
    for row in cal.itertuples():
        idx = pd.date_range(row.open, row.close, freq="min", inclusive="right")
        pieces.append(
            pd.DataFrame(
                {
                    "low": price - 0.1,
                    "high": price + 0.2,
                    "close": price,
                    "open": price,
                    "volume": 100,
                    "available_at": idx,
                },
                index=idx,
            )
        )
    return pd.concat(pieces).rename_axis("bar_end")


def test_window_stop_budget_and_expiry():
    cal = schedule("2026-12-01", "2026-12-01")
    frame = bars(cal)
    day = {"2026-12-01"}
    frame.loc[frame.index[30:60], "low"] = 50.1
    frame.loc[frame.index[30:60], ["open", "close"]] = 50.15
    frame.iloc[30, 0] = 49
    assert run(cal, frame, day, D(0))["events"][0]["reason"] == "entry_expired"
    frame.iloc[32, 0] = 49.9
    frame.loc[frame.index[160], ["low", "close"]] = 49.8
    result = run(cal, frame, day, D(0))
    (event,) = result["events"]
    assert event["reason"] == "protective_stop"
    assert event["entry_fill"] == frame.index[32].isoformat()
    assert event["exit_fill"] == frame.index[162].isoformat()
    assert result["net"] == (D(event["sale"]) - D(event["cap"])) * event["shares"] - D(
        event["fees"]
    )
    assert run(cal, bars(cal, 2000), day, D(0))["events"][0]["reason"] == "budget"
    unresolved = run(cal, frame.drop(frame.index[162]), day, D(0))
    assert unresolved["terminal"] == "unresolved_exit" and unresolved["ending_equity"] is None
    huber.reconcile_cash(unresolved)
    huber.reconcile_cash(result)
    result["states"][-1]["unsettled"] += D(".01")
    with pytest.raises(ValueError, match="state differs"):
        huber.reconcile_cash(result)


def test_warmup_and_missing_session():
    cal = schedule("2026-11-30", "2026-12-03")
    frame = bars(cal).reset_index()
    assert set(huber.features(frame, cal)) == {"2026-12-01", "2026-12-02", "2026-12-03"}
    frame = frame[frame.bar_end.dt.day != 1]
    assert set(huber.features(frame, cal)) == {"2026-12-03"}


def test_terminal_carry_and_gate():
    cal = schedule("2026-12-01", "2026-12-02")
    frame = bars(cal)
    frame.loc[frame.index[50], ["low", "close"]] = 40
    frame.iloc[52, 0] = 40
    result = run(cal, frame, set(cal.index.strftime("%Y-%m-%d")), D(0))
    assert result["terminal"] == "drawdown_halt"
    assert result["states"][0]["equity"] == result["states"][1]["settled"]
    assert result["events"][-1]["reason"] == "terminal_skip"
    control = {"terminal": None, "net_per_trade": 1}
    model = {"terminal": None, "closed_trades": 19, "net": 2, "net_per_trade": 2}
    assert huber.verdict(model, control, []) == "inconclusive_insufficient_closes"
    model["closed_trades"] = 20
    assert huber.verdict(model, control, []) == "passed"
    assert huber.verdict({**model, "net_per_trade": 1}, control, []) == "failed_performance"
    assert huber.verdict({**model, "terminal": "unresolved_exit"}, control, True) == "failed_risk"
    assert huber.verdict(model, control, True) == "inconclusive_missing_evidence"


def test_tape_boundary_and_restart(tmp_path):
    from types import SimpleNamespace

    end = pd.Timestamp("2026-12-01 15:30Z")
    start = end - pd.Timedelta(minutes=29)
    rows = [
        {"t": str(stamp), "bp": 49, "ap": 50, "bs": 1, "as": 1}
        for stamp in [start - pd.Timedelta(seconds=1), start, end]
    ]
    body = json.dumps({"quotes": {"XLF": rows}}).encode()

    class Client:
        fail = True

        def pages(self, *args):
            yield SimpleNamespace(body=body)
            if self.fail:
                raise OSError("interrupt")

    client = Client()
    now = pd.Timestamp("2026-12-01 22:00Z")
    with pytest.raises(OSError):
        active.collect(tmp_path, now, lambda: client)
    assert not list(tmp_path.rglob("manifest.json"))
    client.fail = False
    active.collect(tmp_path, now, lambda: client)
    active.collect(tmp_path, now, lambda: pytest.fail("unneeded provider"))
    evidence = active.tape_evidence(tmp_path, "2026-12-01", start, end, D(50))
    assert evidence["ask_at_cap_count"] == 1
    assert (
        active.tape_evidence(tmp_path, "2026-12-01", start, end, D(50), filled_at=start)[
            "ask_at_cap_count"
        ]
        == 0
    )
    (path,) = tmp_path.rglob("pages.gz")
    assert gzip.decompress(path.read_bytes()) == struct.pack(">I", len(body)) + body
    assert hashlib.sha256(path.read_bytes()).hexdigest() == evidence["sha256"]
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed"):
        active.collect(tmp_path, now, lambda: client)


@pytest.fixture
def synthetic_fit(tmp_path, monkeypatch):
    """Bind the test model in a temporary registration using the normal verifier."""
    huber.verify_bindings(huber.REPO, huber.ID)
    registration = Path("research/registrations") / huber.ID
    config_path = registration / "config.json"
    config = json.loads((huber.REPO / config_path).read_bytes())

    fit = tmp_path / "data/v1-forward-huber-quote/fit.json"
    fit.parent.mkdir(parents=True)
    # A wide SPY opening range alone is sufficient for this synthetic model to enter.
    coef = [0] * 10
    coef[7] = 1
    model = {"center": [0] * 10, "scale": [1] * 10, "coef": coef, "intercept": -0.05}
    fit.write_text(json.dumps({"fit": model}))
    config["fit_sha256"] = huber.sha256(fit)
    (tmp_path / registration).mkdir(parents=True)
    (tmp_path / config_path).write_text(json.dumps(config))
    bindings = {"files": {str(config_path): huber.sha256(tmp_path / config_path)}}
    (tmp_path / registration / "bindings.json").write_text(json.dumps(bindings))
    monkeypatch.setattr(huber, "REPO", tmp_path)
    monkeypatch.setattr(huber, "FIT_SHA256", config["fit_sha256"])
    return fit


def test_blind_publication_deterministic_and_hash_bound(tmp_path, monkeypatch, synthetic_fit):
    cal = schedule("2026-11-30", "2027-06-01")
    due = cal.close.iloc[-1] + pd.Timedelta(minutes=20)

    def forbidden(*_):
        pytest.fail("Read forward bars before publication")

    monkeypatch.setattr(huber, "load_bars", forbidden)
    huber.evaluate(tmp_path, due - pd.Timedelta(microseconds=1))
    path = tmp_path / "data/huber-account-v1/result.json"
    assert not path.exists()
    # Five real calendar sessions of synthetic prices; remaining archive intentionally absent.
    sample = bars(cal.iloc[:5]).reset_index()
    hashes = {"fixture": "original"}

    def loader(*_):
        return (
            {"SPY": sample, "XLF": sample},
            hashes,
            [["fixture", "XLF", "remaining sessions absent"]],
        )

    monkeypatch.setattr(huber, "load_bars", loader)
    huber.evaluate(tmp_path, due)
    original = path.read_bytes()
    result = json.loads(original)
    assert len(result["signals"]) == 4 and result["calendar"][0]["excluded"] == ["warmup"]
    assert result["verdict"] == "inconclusive_missing_evidence"
    assert len(result["scenarios"]["5"]["cash"]["states"]) == 126
    huber.evaluate(tmp_path, due)
    assert path.read_bytes() == original
    hashes["fixture"] = "different"
    with pytest.raises(ValueError, match="Changed inputs"):
        huber.evaluate(tmp_path, due)
    with synthetic_fit.open("ab") as stream:
        stream.write(b" ")
    with pytest.raises(ValueError, match="Changed Huber fit"):
        huber.evaluate(tmp_path, due)


def test_real_snapshot_io_and_checksum(tmp_path):
    from datetime import UTC, datetime

    from tradingbuddy.data.alpaca import Page
    from tradingbuddy.data.collect import bar_parameters
    from tradingbuddy.data.snapshots import fetch_snapshot, verify_snapshot, write_json

    cal = schedule("2026-11-30", "2026-12-01")
    for session, timing in cal.iterrows():
        day = str(session.date())
        for symbol in ("XLF", "SPY"):
            folder = tmp_path / huber.ARCHIVE / day / symbol
            params = bar_parameters(symbol, "sip", day, day)
            entries = [
                {"t": t.isoformat(), "o": 50, "h": 50.5, "l": 49.9, "c": 50, "v": 100}
                for t in pd.date_range(timing.open, timing.close, freq="min", inclusive="left")
            ]
            payload = {"bars": {symbol: entries}, "next_page_token": None}

            class Client:
                def pages(self, kind, request, body=payload):
                    yield Page(
                        json.dumps(body).encode(), body, request, datetime.now(UTC).isoformat()
                    )

            snap = fetch_snapshot(Client(), folder, "bars", params, roles=["fixture"])
            write_json(
                folder / "snapshot.json",
                {
                    "path": str(snap.relative_to(tmp_path)),
                    "checksum": verify_snapshot(snap)["checksum"],
                },
            )
    frames, hashes, missing = huber.load_bars(tmp_path, cal)
    assert len(hashes) == 4 and not missing
    assert len(huber.features(frames["SPY"], cal)) == 1
    damaged = next(tmp_path.rglob("*.parquet"))
    with damaged.open("ab") as stream:
        stream.write(b"!")
    with pytest.raises(ValueError, match="checksum"):
        huber.load_bars(tmp_path, cal)


def test_capped_quote_day_does_not_block_next_session(tmp_path, monkeypatch):
    from types import SimpleNamespace

    class Client:
        def pages(self, kind, params):
            yield SimpleNamespace(
                body=b"!" * 101 if "12-01" in params["start"] else b'{"quotes":{}}'
            )

    monkeypatch.setattr(active, "LIMIT", 100)
    now = pd.Timestamp("2026-12-02 22:00Z")
    active.collect(tmp_path, now, Client)
    folder = tmp_path / active.ARCHIVE
    assert (
        json.loads((folder / "2026-12-01/manifest.json").read_bytes())["status"] == "exceeds_limit"
    )
    assert not (folder / "2026-12-01/pages.gz").exists()
    assert (folder / "2026-12-02/pages.gz").is_file()
    active.collect(tmp_path, now, lambda: pytest.fail("Unneeded recovery request"))


def test_complete_126_session_synthetic_publication(tmp_path, monkeypatch, synthetic_fit):
    cal = schedule("2026-11-30", "2027-06-01")
    xlf = bars(cal).reset_index()
    spy = xlf.copy()
    # A wide synthetic SPY opening range selects every eligible day.
    first_minutes = spy.bar_end.isin(cal.open + pd.Timedelta(minutes=1))
    spy.loc[first_minutes, "high"] = 56.0
    spy.loc[first_minutes, "volume"] = 1
    monkeypatch.setattr(
        huber, "load_bars", lambda *_: ({"XLF": xlf, "SPY": spy}, {"synthetic": "full"}, [])
    )
    huber.evaluate(tmp_path, cal.close.iloc[-1] + pd.Timedelta(minutes=20))
    result = json.loads((tmp_path / "data/huber-account-v1/result.json").read_bytes())
    assert len(result["signals"]) == 124
    assert result["verdict"] == "failed_risk"
    for scenario in result["scenarios"].values():
        assert scenario["huber"]["attempt_counts"]["policy_selected"] == 124
        assert scenario["huber"]["terminal"] == "drawdown_halt"
        assert len(scenario["huber"]["states"]) == 126
        assert scenario["huber"]["states"][-1]["shares"] == 0
        assert D(scenario["equity_difference"]["unconditional"]) == 0
        assert D(scenario["cash"]["ending_equity"]) == 1000
