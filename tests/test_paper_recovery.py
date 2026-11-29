import json
import signal
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

# The supervised harness is deliberately outside both installed v0 packages.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drills import paper_recovery as supervisor  # noqa: E402
from drills.brokers import AlpacaPaper, FakeBroker  # noqa: E402
from drills.recovery import CLIENT_ID, SYMBOL, Blocked, Journal, intent, reconcile  # noqa: E402


def events(folder):
    return [json.loads(row) for row in (folder / "supervisor.jsonl").read_text().splitlines()]


def test_kill_after_partial_then_recover_twice(tmp_path):
    result = supervisor.run("fake", tmp_path)
    assert result["status"] == "partial_fill_crash_reconciled"
    assert result["executor_exit"] == -signal.SIGKILL
    assert result["first_recovery"] == result["latest_recovery"]
    state = result["latest_recovery"]
    assert (state["filled_shares"], state["unfilled_shares"], state["cash"]) == ("1", "1", "950.00")
    assert state["open_orders"] == 1 and not state["entry_allowed"]
    log = events(tmp_path)
    assert [row["event"] for row in log] == [
        "second_executor_denied",
        "submission_attempt",
        "broker_observation_before_kill",
        "executor_killed",
        "restart_verified",
    ]
    assert log[3]["acknowledgments_delivered"] == 0
    journal = Journal(tmp_path)
    assert journal.last("intent")["at"] < log[1]["utc"]
    assert journal.last("intent")["intent"]["client_order_id"] == CLIENT_ID
    broker = FakeBroker(tmp_path)
    assert supervisor.run("fake", tmp_path)["new_submissions"] == 0
    with broker.connect() as db:
        db.execute("UPDATE account SET cash='951'")
    with pytest.raises(Blocked, match="cash mismatch"):
        supervisor.run("fake", tmp_path)
    assert journal.last("alert")["entry_allowed"] is False
    with broker.connect() as db:
        db.execute("DELETE FROM orders")
    with pytest.raises(Blocked, match="client ID unresolved"):
        supervisor.run("fake", tmp_path)
    assert journal.last("alert")["reason"] == "client ID unresolved"
    assert broker.count() == 1
    journal.db.close()


def test_ambiguous_transport_is_recovered_without_resubmission(tmp_path, monkeypatch):
    real_submit = FakeBroker.submit

    def lose_response(self, order):
        real_submit(self, order)
        raise TimeoutError("response lost upstream")

    monkeypatch.setattr(FakeBroker, "submit", lose_response)
    with pytest.raises(Blocked, match="existing intent reconciled"):
        supervisor.run("fake", tmp_path)
    assert events(tmp_path)[-1]["state"]["filled_shares"] == "1"
    assert FakeBroker(tmp_path).count() == 1


@pytest.fixture
def accepted(tmp_path):
    broker = FakeBroker(tmp_path)
    order = intent(broker.health(), "1000.00", datetime.now(UTC))
    saved = {"account": broker.book()["account"], "intent": order, "cash": "1000.00"}
    broker.submit(order)
    book = broker.book()
    return saved, book["orders"][0], book


@pytest.mark.parametrize(
    "fault",
    [
        "account",
        "extra order",
        "wrong order terms",
        "wrong qty",
        "missing fill",
        "duplicate fill",
        "foreign fill",
        "wrong position",
        "wrong cash",
        "unknown lifecycle",
        "false terminal",
        "wrong average",
        "fill above limit",
    ],
)
def test_conflicting_broker_evidence_blocks(accepted, fault):
    saved, order, book = accepted
    match fault:
        case "account":
            book["account"] = "other"
        case "extra order":
            book["orders"].append(order)
        case "wrong order terms":
            order["side"] = "sell"
        case "wrong qty":
            order["qty"] = "3"
        case "missing fill":
            book["fills"].clear()
        case "duplicate fill":
            book["fills"] *= 2
        case "foreign fill":
            book["fills"][0]["order_id"] = "foreign"
        case "wrong position":
            book["positions"][SYMBOL] = "2"
        case "wrong cash":
            book["cash"] = "900"
        case "unknown lifecycle":
            order["status"] = "replaced"
        case "false terminal":
            order["status"] = "filled"
        case "wrong average":
            order["filled_avg_price"] = "49.99"
        case "fill above limit":
            book["fills"][0]["price"] = "50.01"
    with pytest.raises(Blocked):
        reconcile(saved, order, book)


def test_terminal_order_gates_and_immutable_fill_history(accepted):
    saved, order, book = accepted
    order["status"] = "canceled"
    partial = reconcile(saved, order, book)
    assert partial["open_orders"] == 0 and not partial["entry_allowed"]
    book["positions"] = {}
    book["fills"] = []
    book["cash"] = saved["cash"]
    order.update(filled_qty="0", filled_avg_price=None)
    assert reconcile(saved, order, book)["entry_allowed"]
    with pytest.raises(Blocked, match="broker history changed"):
        reconcile(saved, order, book, partial)
    order["status"] = "new"
    assert not reconcile(saved, order, book)["entry_allowed"]


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("feed", "sip", "unexpected feed"),
        ("open", False, "session closed"),
        ("quote_time", -2.01, "stale quote"),
        ("quote_time", 0.1, "stale quote"),
        ("heartbeat", -5.01, "stale heartbeat"),
        ("close", 120, "near close"),
        ("bid", "49.00", "spread exceeded"),
        ("bid", "50.01", "invalid quote"),
        ("bid_size", 0, "invalid quote"),
        ("cash", "99.99", "cash or notional"),
    ],
)
def test_execution_limits(tmp_path, field, value, reason):
    health = FakeBroker(tmp_path).health()
    now = datetime.now(UTC)
    if field in {"quote_time", "heartbeat", "close"}:
        value = (now + timedelta(seconds=value)).isoformat()
    cash = value if field == "cash" else "1000"
    health[field] = value
    with pytest.raises(Blocked, match=reason):
        intent(health, cash, now)


def test_paper_last_mile_checks_and_transport(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPACA_PAPER", "true")
    monkeypatch.setenv("ALPACA_API_KEY", "fixture-key")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "fixture-secret")
    monkeypatch.setattr(AlpacaPaper, "STATE_DIR", tmp_path)
    (tmp_path / "account-pin").write_text("000000000000")
    broker = AlpacaPaper()
    health = FakeBroker(tmp_path).health()
    order = intent(health, "1000", datetime.now(UTC))
    calls = []

    class Response:
        status_code = 200

        def json(self):
            return {}

    def transport(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return Response()

    book = {"positions": {}, "orders": [], "fills": [], "cash": "1000", "can_submit": True}
    monkeypatch.setattr(broker, "book", lambda: book)
    monkeypatch.setattr(broker, "health", lambda: health)
    monkeypatch.setattr("requests.request", transport)
    broker.submit(order)
    assert len(calls) == 1
    method, url, kwargs = calls.pop()
    assert (method, url) == ("POST", "https://paper-api.alpaca.markets/v2/orders")
    assert kwargs["allow_redirects"] is False and kwargs["json"] == order
    health["open"] = False
    with pytest.raises(Blocked, match="session closed"):
        broker.submit(order)
    health.update(open=True, bid="48.99", ask="49.00")
    book["cash"] = "98.00"
    with pytest.raises(Blocked, match="instruction or executable quote changed"):
        broker.submit(order)
    book["orders"] = ["foreign"]
    with pytest.raises(Blocked, match="account no longer empty"):
        broker.submit(order)
    assert calls == []


def test_ambiguous_request_without_broker_order_remains_blocked(tmp_path, monkeypatch):
    def timeout_before_accept(self, order):
        raise TimeoutError("no acceptance observed")

    monkeypatch.setattr(FakeBroker, "submit", timeout_before_accept)
    with pytest.raises(Blocked, match="client ID unresolved"):
        supervisor.run("fake", tmp_path)
    with pytest.raises(Blocked, match="client ID unresolved"):
        supervisor.run("fake", tmp_path)
    assert sum(e["event"] == "submission_attempt" for e in events(tmp_path)) == 1
    assert FakeBroker(tmp_path).count() == 0
    j = Journal(tmp_path)
    assert j.last("alert")["entry_allowed"] is False
    j.db.close()


def test_paper_identity_and_client_id_lookup(monkeypatch, tmp_path):
    import hashlib

    monkeypatch.setenv("ALPACA_PAPER", "true")
    monkeypatch.setenv("ALPACA_API_KEY", "fixture")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "fixture")
    monkeypatch.setattr(AlpacaPaper, "STATE_DIR", tmp_path)
    (tmp_path / "account-pin").write_text("000000000000")
    broker = AlpacaPaper()
    calls = []

    def request(path, **kwargs):
        calls.append((path, kwargs))
        return {"id": "test-account", "cash": "1000"} if path == "/account" else None

    monkeypatch.setattr(broker, "request", request)
    with pytest.raises(Blocked, match="identity mismatch"):
        broker.account()
    monkeypatch.setattr(broker, "pin", hashlib.sha256(b"test-account").hexdigest()[:12])
    assert broker.account()[0] == broker.pin
    assert broker.lookup(CLIENT_ID) is None
    assert calls[-1] == (
        "/orders:by_client_order_id",
        {
            "params": {"client_order_id": CLIENT_ID},
            "missing": True,
        },
    )


@pytest.mark.parametrize("value", [None, "", "../alternate", "A" * 12])
def test_paper_account_requires_valid_local_pin(tmp_path, monkeypatch, value):
    monkeypatch.setattr(AlpacaPaper, "STATE_DIR", tmp_path)
    if value is not None:
        (tmp_path / "account-pin").write_text(value)
    with pytest.raises(Blocked, match="paper account pin"):
        AlpacaPaper.account_pin()
