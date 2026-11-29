"""Deterministic one-intent recovery drill. Independent of the v0 trading package."""

import fcntl
import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

D = Decimal
CLIENT_ID = "tb-recovery-001"
SYMBOL = "XLF"
QUANTITY = 2
MAX_NOTIONAL = D("150")
MAX_QUOTE_AGE = 2
MAX_SPREAD_BPS = 10
MAX_HEARTBEAT_AGE = 5


class Blocked(RuntimeError):
    pass


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def iso_now():
    return datetime.now(UTC).isoformat()


def age_seconds(now, value):
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo is not None, "timestamp missing timezone")
    return (now - stamp).total_seconds()


def intent(health, cash, now):
    require(health["feed"] == "iex" and health["symbol"] == SYMBOL, "unexpected feed or symbol")
    require(health["open"], "regular session closed")
    require(0 <= age_seconds(now, health["heartbeat"]) <= MAX_HEARTBEAT_AGE, "stale heartbeat")
    require(0 <= age_seconds(now, health["quote_time"]) <= MAX_QUOTE_AGE, "stale quote")
    # Stay away from session boundaries during the supervised fault injection.
    require(datetime.fromisoformat(health["close"]) > now + timedelta(minutes=2), "near close")
    bid, ask = D(health["bid"]), D(health["ask"])
    require(0 < bid <= ask and min(health["bid_size"], health["ask_size"]) > 0, "invalid quote")
    require((ask - bid) * 20000 <= (bid + ask) * MAX_SPREAD_BPS, "spread exceeded")
    limit = ask.quantize(D(".01"), rounding=ROUND_CEILING)
    require(limit * QUANTITY <= min(MAX_NOTIONAL, D(cash)), "cash or notional limit")
    return {
        "client_order_id": CLIENT_ID,
        "symbol": SYMBOL,
        "side": "buy",
        "type": "limit",
        "time_in_force": "ioc",
        "qty": str(QUANTITY),
        "limit_price": str(limit),
    }


@contextmanager
def exclusive(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Blocked("second executor denied") from None
        yield


class Journal:
    def __init__(self, folder):
        self.db = sqlite3.connect(folder / "intent.sqlite")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, kind, payload)"
        )

    def append(self, kind, payload):
        with self.db:
            self.db.execute(
                "INSERT INTO events(kind,payload) VALUES(?,?)",
                (kind, json.dumps({"at": iso_now(), **payload}, sort_keys=True)),
            )

    def last(self, kind):
        row = self.db.execute(
            "SELECT payload FROM events WHERE kind=? ORDER BY seq DESC LIMIT 1", (kind,)
        ).fetchone()
        return json.loads(row[0]) if row else None


def reconcile(saved, order, book, previous=None):
    instruction = saved["intent"]
    require(book["account"] == saved["account"], "account identity changed")
    require(order is not None, "client ID unresolved")
    require(len(book["orders"]) == 1 and book["orders"][0] == order, "conflicting account orders")
    require(
        all(
            order.get(k) == instruction[k]
            for k in ("client_order_id", "symbol", "side", "type", "time_in_force")
        ),
        "order terms mismatch",
    )
    require(
        D(order["qty"]) == D(instruction["qty"])
        and D(order["limit_price"]) == D(instruction["limit_price"]),
        "order size or cap mismatch",
    )
    require(bool(order["id"]), "missing broker order ID")
    fills = {}
    shares = cost = D(0)
    for row in book["fills"]:
        require(
            row["order_id"] == order["id"] and row["symbol"] == SYMBOL and row["side"] == "buy",
            "unmatched fill",
        )
        require(row["id"] and row["id"] not in fills, "duplicate or missing fill ID")
        qty, price = D(row["qty"]), D(row["price"])
        require(qty > 0 and 0 < price <= D(instruction["limit_price"]), "invalid fill economics")
        fills[row["id"]] = row
        shares += qty
        cost += qty * price
    if previous:
        require(
            previous["broker_id"] == order["id"]
            and all(fills.get(k) == v for k, v in previous["fills"].items()),
            "broker history changed",
        )
        if previous["status"] in {"filled", "canceled", "expired", "rejected"}:
            require(
                previous["status"] == order["status"] and previous["fills"] == fills,
                "terminal history changed",
            )
    status = order["status"]
    remaining = D(instruction["qty"]) - shares
    require(shares == D(order["filled_qty"]) and remaining >= 0, "fill quantity mismatch")
    if shares:
        require(
            abs(D(order["filled_avg_price"]) - cost / shares) <= D(".000001"),
            "average fill price mismatch",
        )
    require(
        (status in {"accepted", "pending_new", "new", "rejected"} and shares == 0)
        or (status == "partially_filled" and shares > 0 and remaining > 0)
        or (status == "filled" and remaining == 0)
        or (status in {"canceled", "expired"} and remaining > 0),
        "unsupported order state",
    )
    positions = book["positions"]
    require(
        (not shares and not positions)
        or (shares > 0 and set(positions) == {SYMBOL} and D(positions[SYMBOL]) == shares),
        "position mismatch",
    )
    cash = D(saved["cash"]) - cost
    require(cash == D(book["cash"]), "cash mismatch")
    return {
        "broker_id": order["id"],
        "status": status,
        "filled_shares": str(shares),
        "unfilled_shares": str(remaining),
        "cash": str(cash),
        "fills": fills,
        "open_orders": int(status in {"accepted", "new", "pending_new", "partially_filled"}),
        "entry_allowed": shares == 0 and status in {"canceled", "expired", "rejected"},
    }


def execute(folder, broker, send_once, *, start):
    with exclusive(folder / "executor.lock"):
        journal = Journal(folder)
        try:
            saved = journal.last("intent")
            if saved is not None:
                order = broker.lookup(saved["intent"]["client_order_id"])
                book = broker.book()
                state = reconcile(saved, order, book, journal.last("reconciled"))
                journal.append("reconciled", state)
                return state
            require(start, "no saved intent to recover")
            book = broker.book()
            require(
                not any(book[k] for k in ("orders", "positions", "fills")),
                "dedicated account not empty",
            )
            require(book["can_submit"], "broker account restricted")
            health = broker.health()
            now = datetime.now(UTC)
            order = intent(health, book["cash"], now)
            journal.append(
                "intent",
                {
                    "account": book["account"],
                    "cash": book["cash"],
                    "intent": order,
                    "health": health,
                    "session_date": now.astimezone(ZoneInfo("America/New_York")).date().isoformat(),
                },
            )
            # From this commit onward a restart can only query and reconcile.
            send_once(order)
            raise Blocked("unexpected submission acknowledgment in fault drill")
        except Exception as exc:
            journal.append("alert", {"entry_allowed": False, "reason": str(exc)})
            raise
        finally:
            journal.db.close()
