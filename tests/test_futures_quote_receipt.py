import base64
import json
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from tradingbuddy.research.futures_quote_receipt import EPOCH, UNDEF_PRICE, verify_futures_quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_xlf_cutoff_inputs as combined  # noqa: E402
import audit_xlf_futures_receipt as audit  # noqa: E402
import observe_xlf_futures_quote as observer  # noqa: E402

CUTOFF = datetime(2026, 12, 4, 15, tzinfo=UTC)
CUTOFF_NS = ((CUTOFF - EPOCH) // timedelta(seconds=1)) * 10**9
CONTRACT = "XAFZ6"


@pytest.fixture
def receipt():
    return {
        "version": 1,
        "dataset": "GLBX.MDP3",
        "schema": "mbp-1",
        "mode": "live",
        "mapping": {
            "stype_in": "raw_symbol",
            "stype_in_symbol": CONTRACT,
            "stype_out": "raw_symbol",
            "stype_out_symbol": CONTRACT,
            "instrument_id": 19,
            "start_ts": CUTOFF_NS - 60 * 10**9,
            "end_ts": CUTOFF_NS + 60 * 10**9,
            "local_received_ns": CUTOFF_NS - 30 * 10**9,
        },
        "book": {
            "rtype": 1,
            "publisher_id": 1,
            "instrument_id": 19,
            "ts_event": CUTOFF_NS - 5 * 10**9,
            "ts_recv": CUTOFF_NS - 4 * 10**9,
            "local_received_ns": CUTOFF_NS - 3 * 10**9,
            "flags": 128,
            "bid_px_00": 690_500_000_000,
            "ask_px_00": 691_000_000_000,
            "bid_sz_00": 2,
            "ask_sz_00": 1,
        },
        "available_at_ns": CUTOFF_NS,
    }


def verify(receipt):
    return verify_futures_quote(
        json.dumps(receipt).encode(),
        contract=CONTRACT,
        cutoff=CUTOFF,
        max_quote_age=timedelta(seconds=5),
    )


def test_verifies_one_receipt_at_exact_cutoff(receipt):
    report = verify(receipt)
    assert report["status"] == "two_sided_by_cutoff"
    assert report["receipt_sha256"] == sha256(json.dumps(receipt).encode()).hexdigest()
    assert report["quote_age_at_cutoff_ns"] == 5 * 10**9
    assert report["session_date_et"] == "2026-12-04"
    assert report["event_ns"] < report["vendor_received_ns"] < report["local_received_ns"]


@pytest.mark.parametrize(
    ("section", "field", "value", "expected"),
    [
        (None, "available_at_ns", CUTOFF_NS + 1, "available_after_cutoff"),
        ("book", "ts_event", CUTOFF_NS - 5 * 10**9 - 1, "stale_quote"),
        ("book", "ts_recv", CUTOFF_NS - 2 * 10**9, "invalid_receipt_clocks"),
        ("mapping", "local_received_ns", CUTOFF_NS + 1, "invalid_receipt_clocks"),
        ("mapping", "end_ts", CUTOFF_NS - 5 * 10**9, "exact_contract_unverified"),
        ("mapping", "stype_in_symbol", "XAF.c.0", "exact_contract_unverified"),
        ("mapping", "stype_out_symbol", "XAFH7", "exact_contract_unverified"),
        ("book", "instrument_id", 20, "exact_contract_unverified"),
        ("book", "flags", 128 | 32, "unusable_book_flags"),
        ("book", "flags", 128 | 8, "unusable_book_flags"),
        ("book", "flags", 128 | 4, "unusable_book_flags"),
        ("book", "flags", 0, "unusable_book_flags"),
        ("book", "bid_sz_00", 0, "unusable_book"),
        ("book", "ask_px_00", UNDEF_PRICE, "unusable_book"),
        ("book", "ask_px_00", 690_000_000_000, "unusable_book"),
    ],
)
def test_blocks_unusable_evidence(receipt, section, field, value, expected):
    (receipt[section] if section else receipt)[field] = value
    assert verify(receipt)["status"] == expected


def test_requires_local_quote_clock_instead_of_vendor_clock(receipt):
    receipt["book"].pop("local_received_ns")
    with pytest.raises(ValueError, match="local_received_ns"):
        verify(receipt)


def test_verifier_rejects_a_continuous_contract_as_the_expected_input(receipt):
    with pytest.raises(ValueError, match="exact contract"):
        verify_futures_quote(
            json.dumps(receipt).encode(),
            contract="XAF.c.0",
            cutoff=CUTOFF,
            max_quote_age=timedelta(seconds=5),
        )


def test_archived_receipt_can_be_replayed_through_the_cli(receipt, tmp_path, monkeypatch, capsys):
    capture = tmp_path / audit.ARCHIVE / "2026-12-04" / "capture.json"
    capture.parent.mkdir(parents=True)
    capture.write_text(json.dumps(receipt))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "audit_xlf_futures_receipt.py",
            "--root",
            str(tmp_path),
            "--session",
            "2026-12-04",
            "--contract",
            CONTRACT,
            "--max-quote-age-ms",
            "5000",
        ],
    )

    class Clock(datetime):
        current = CUTOFF - timedelta(microseconds=1)

        @classmethod
        def now(cls, _):
            return cls.current

    monkeypatch.setattr(audit, "datetime", Clock)
    audit.main()
    assert json.loads(capsys.readouterr().out)["status"] == "pending"
    Clock.current = CUTOFF
    audit.main()
    assert json.loads(capsys.readouterr().out) == verify(receipt)


class Message(SimpleNamespace):
    def __bytes__(self):
        return observer.canonical({"type": type(self).__name__, "fields": vars(self)})


class Book(Message):
    pass


class Mapping(Message):
    pass


class System(Message):
    pass


class GatewayError(Message):
    pass


class FakeDecoder:
    def __init__(self, *, has_metadata, input_version):
        assert not has_metadata and input_version == 3

    def write(self, payload):
        self.record = json.loads(payload)

    def decode(self):
        cls = {item.__name__: item for item in (Book, Mapping, System, GatewayError)}
        return [cls[self.record["type"]](**self.record["fields"])]


def frame(record, receive_ns, available_ns=None):
    return {
        "received_ns": receive_ns,
        "available_ns": receive_ns if available_ns is None else available_ns,
        "dbn": base64.b64encode(bytes(record)).decode(),
    }


@pytest.fixture
def stream(receipt):
    mapping_fields, book_fields = dict(receipt["mapping"]), dict(receipt["book"])
    mapping_received = mapping_fields.pop("local_received_ns")
    book_received = book_fields.pop("local_received_ns")
    return {
        "version": 1,
        "sdk_version": "fixture",
        "schema": "mbp-1",
        "dbn_version": 3,
        "dataset": "GLBX.MDP3",
        "contract": CONTRACT,
        "session_date_et": "2026-12-04",
        "cutoff_ns": CUTOFF_NS,
        "requested_ns": CUTOFF_NS - 40 * 10**9,
        "checkpoint_ns": CUTOFF_NS + 1,
        "ended_ns": CUTOFF_NS + 10,
        "transport_status": "cutoff_reached",
        "connected_at_checkpoint": True,
        "received_dataset": "GLBX.MDP3",
        "frames": [
            frame(Mapping(**mapping_fields), mapping_received),
            frame(Book(**book_fields), book_received),
        ],
        "callback_failures_ns": [],
    }


def fake_dbn():
    return SimpleNamespace(
        DBNDecoder=FakeDecoder,
        MBP1Msg=Book,
        SymbolMappingMsg=Mapping,
        ErrorMsg=GatewayError,
        SystemMsg=System,
        SystemCode=SimpleNamespace(SLOW_READER_WARNING=2),
    )


def envelope(stream, *, digest=None):
    return {
        "stream": stream,
        "sha256": digest or sha256(observer.canonical(stream)).hexdigest(),
    }


def replay(stream, *, digest=None):
    return audit.replay_stream(
        observer.canonical(envelope(stream, digest=digest)),
        dbn=fake_dbn(),
        contract=CONTRACT,
        cutoff=CUTOFF,
        max_quote_age=timedelta(seconds=5),
    )


def test_combined_audit_uses_only_a_completed_exact_contract_stream(tmp_path, monkeypatch, stream):
    session = CUTOFF.date()
    name = (CUTOFF - timedelta(seconds=40)).strftime("%Y%m%dT%H%M%S%fZ")
    selection = audit.StreamSelection(name, CONTRACT, timedelta(seconds=5))
    archive = tmp_path / audit.ARCHIVE / str(session) / "stream" / f"{name}.json"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(observer.canonical(envelope(stream, digest="invalid")))
    monkeypatch.setattr(audit, "load_dbn", fake_dbn)

    before_close = combined.audit(tmp_path, session, CUTOFF, futures_stream=selection)
    assert before_close["blockers"]["futures_quote"] == "missing"
    after_close = CUTOFF + timedelta(microseconds=1)
    corrupted = combined.audit(tmp_path, session, after_close, futures_stream=selection)
    assert corrupted["blockers"]["futures_quote"] == "unverifiable"
    assert "checksum mismatch" in corrupted["inputs"]["futures_quote"]["reason"]

    valid = envelope(stream)
    archive.write_bytes(observer.canonical(valid))
    report = combined.audit(tmp_path, session, after_close, futures_stream=selection)
    assert "futures_quote" not in report["blockers"]
    observed = report["inputs"]["futures_quote"]
    assert observed["status"] == "observed" and observed["attempt"] == name
    assert observed["contract"] == CONTRACT and observed["max_quote_age_microseconds"] == 5_000_000
    assert observed["evidence"]["stream_sha256"] == valid["sha256"]
    assert observed["evidence"]["stream_closed_at_ns"] == stream["ended_ns"]
    assert report["blockers"]["futures_position"] == "unobserved"
    assert report["blockers"]["cash_and_margin"] == "unobserved"
    assert not report["full_basket_ready"]

    stale = audit.StreamSelection(name, CONTRACT, timedelta(milliseconds=4999))
    tighter = combined.audit(tmp_path, session, after_close, futures_stream=stale)
    assert tighter["blockers"]["futures_quote"] == "stale_quote"


def test_replay_ignores_book_and_gateway_error_available_after_cutoff(stream, receipt):
    expected = replay(stream)
    assert expected["status"] == "two_sided_by_cutoff"
    stream["frames"].extend(
        [
            frame(Book(**receipt["book"]), CUTOFF_NS, CUTOFF_NS + 1),
            frame(GatewayError(), CUTOFF_NS + 2),
        ]
    )
    actual = replay(stream)
    assert actual["receipt_sha256"] == expected["receipt_sha256"]
    assert actual["stream_sha256"] != expected["stream_sha256"]


def test_replay_uses_latest_book_even_if_it_is_unusable(stream, receipt):
    bad_book = {**receipt["book"], "ts_event": CUTOFF_NS - 50, "ts_recv": CUTOFF_NS - 20}
    stream["frames"].append(frame(Book(**{**bad_book, "bid_sz_00": 0}), CUTOFF_NS - 10))
    assert replay(stream)["status"] == "unusable_book"


def test_replay_blocks_an_unrecovered_gap_before_the_cutoff(stream, receipt):
    book = receipt["book"]
    stream["frames"].insert(
        1,
        frame(Book(**{**book, "flags": 128 | 4}), book["local_received_ns"] - 1),
    )
    assert replay(stream)["status"] == "book_continuity_unverified"


@pytest.mark.parametrize(
    ("message", "status"),
    [(GatewayError(), "stream_error_by_cutoff"), (System(code=2), "stream_error_by_cutoff")],
)
def test_replay_blocks_gateway_errors_and_slow_reader_warning(stream, message, status):
    stream["frames"].append(frame(message, CUTOFF_NS))
    assert replay(stream)["status"] == status


def test_replay_validates_transport_and_stream_checksum(stream):
    digest = sha256(observer.canonical(stream)).hexdigest()
    stream["connected_at_checkpoint"] = False
    with pytest.raises(ValueError, match="checksum mismatch"):
        replay(stream, digest=digest)
    assert replay(stream)["status"] == "transport_unverified"


def test_replay_requires_gateway_dataset_metadata(stream):
    stream["received_dataset"] = None
    assert replay(stream)["status"] == "session_dataset_unverified"


def test_capture_uses_one_exact_subscription_and_records_local_clocks(monkeypatch):
    class Client:
        connected = False
        metadata = SimpleNamespace(dataset="GLBX.MDP3")

        def add_callback(self, callback, _error_callback):
            self.callback = callback

        def subscribe(self, **parameters):
            assert parameters == {
                "dataset": "GLBX.MDP3",
                "schema": "mbp-1",
                "symbols": CONTRACT,
                "stype_in": "raw_symbol",
                "start": None,
                "snapshot": False,
            }

        def start(self):
            self.connected = True
            self.callback(System(code=1))

        def is_connected(self):
            return self.connected

        def terminate(self):
            self.connected = False

        def block_for_close(self, *, timeout):
            assert timeout == 5 and not self.connected

    times = iter(CUTOFF_NS + offset for offset in (-100, -90, -80, -70, 0, 10))
    monkeypatch.setattr(observer.time, "time_ns", lambda: next(times))
    monkeypatch.setattr(observer.time, "sleep", lambda delay: None)
    evidence = observer.capture(
        Client(), contract=CONTRACT, cutoff_ns=CUTOFF_NS, bento_error=ValueError
    )
    assert evidence["transport_status"] == "cutoff_reached"
    assert evidence["checkpoint_ns"] == CUTOFF_NS
    assert evidence["received_dataset"] == "GLBX.MDP3"
    assert evidence["frames"] == [frame(System(code=1), CUTOFF_NS - 90, CUTOFF_NS - 80)]
