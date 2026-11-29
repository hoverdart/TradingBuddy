"""Two broker observation boundaries for the stand-alone supervised exercise."""

import hashlib
import json
import os
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import requests

from .recovery import MAX_NOTIONAL, QUANTITY, SYMBOL, Blocked, intent, iso_now, require


class FakeBroker:
    """Separate durable broker book, mutated only by the fault supervisor."""

    def __init__(self, folder):
        self.path = folder / "broker.sqlite"

    def connect(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, body TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS fills (body TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS account (cash TEXT, shares INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS requests (client_id TEXT)")
        with db:
            db.execute(
                "INSERT INTO account SELECT '1000.00',0 WHERE NOT EXISTS (SELECT 1 FROM account)"
            )
        return db

    def health(self):
        return {
            "feed": "iex",
            "symbol": SYMBOL,
            "open": True,
            "heartbeat": iso_now(),
            "quote_time": iso_now(),
            "bid": "49.99",
            "ask": "50.00",
            "bid_size": 1,
            "ask_size": 1,
            "close": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        }

    def submit(self, order):
        db = self.connect()
        with db:
            db.execute("INSERT INTO requests VALUES(?)", (order["client_order_id"],))
        with db:
            accepted = {
                **order,
                "id": "fake-order-1",
                "status": "partially_filled",
                "filled_qty": "1",
                "filled_avg_price": "50.00",
            }
            db.execute(
                "INSERT INTO orders VALUES(?,?)", (order["client_order_id"], json.dumps(accepted))
            )
            db.execute(
                "INSERT INTO fills VALUES(?)",
                (
                    json.dumps(
                        {
                            "id": "fake-fill-1",
                            "order_id": accepted["id"],
                            "side": "buy",
                            "symbol": SYMBOL,
                            "qty": "1",
                            "price": "50.00",
                        }
                    ),
                ),
            )
            db.execute("UPDATE account SET cash='950.00', shares=1")
        db.close()

    def book(self):
        with self.connect() as db:
            cash, shares = db.execute("SELECT cash,shares FROM account").fetchone()
            return {
                "account": "fake-dedicated",
                "can_submit": True,
                "cash": cash,
                "positions": {SYMBOL: str(shares)} if shares else {},
                "orders": [json.loads(r[0]) for r in db.execute("SELECT body FROM orders")],
                "fills": [json.loads(r[0]) for r in db.execute("SELECT body FROM fills")],
            }

    def lookup(self, client_id):
        with self.connect() as db:
            r = db.execute("SELECT body FROM orders WHERE id=?", (client_id,)).fetchone()
            return json.loads(r[0]) if r else None

    def count(self):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM requests").fetchone()[0]


class AlpacaPaper:
    BASE = "https://paper-api.alpaca.markets/v2"
    DATA = "https://data.alpaca.markets/v2"
    STATE_DIR = Path.home() / "Library/Application Support/TradingBuddy-paper-recovery"
    ORDER_KEYS = (
        "id",
        "client_order_id",
        "symbol",
        "side",
        "type",
        "time_in_force",
        "qty",
        "limit_price",
        "filled_qty",
        "filled_avg_price",
        "status",
    )

    @classmethod
    def account_pin(cls):
        path = cls.STATE_DIR / "account-pin"
        require(path.is_file(), "dedicated paper account pin missing")
        pin = path.read_text().strip()
        require(re.fullmatch(r"[0-9a-f]{12}", pin), "invalid dedicated paper account pin")
        return pin

    def __init__(self):
        require(os.environ.get("ALPACA_PAPER", "").lower() == "true", "paper mode required")
        self.pin = self.account_pin()
        self.headers = {
            "APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"],
            "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET_KEY"],
        }

    def request(self, path, *, params=None, order=None, data=False, missing=False):
        base = self.DATA if data else self.BASE
        r = requests.request(
            "POST" if order else "GET",
            base + path,
            params=params,
            json=order,
            headers=self.headers,
            timeout=(3, 6),
            allow_redirects=False,
        )
        if missing and r.status_code == 404:
            return None
        if not 200 <= r.status_code < 300:
            raise Blocked(f"Alpaca {path} HTTP {r.status_code}")
        return r.json()

    def account(self):
        a = self.request("/account")
        account = hashlib.sha256(a["id"].encode()).hexdigest()[:12]
        require(account == self.pin, "dedicated paper account identity mismatch")
        return account, a

    def health(self):
        clock = self.request("/clock")
        q = self.request("/stocks/XLF/quotes/latest", params={"feed": "iex"}, data=True)
        quote = q["quote"]
        return {
            "symbol": q["symbol"],
            "feed": "iex",
            "bid": str(quote["bp"]),
            "ask": str(quote["ap"]),
            "bid_size": quote["bs"],
            "ask_size": quote["as"],
            "quote_time": quote["t"],
            "open": clock["is_open"],
            "close": clock["next_close"],
            "heartbeat": clock["timestamp"],
        }

    def lookup(self, client_id):
        r = self.request(
            "/orders:by_client_order_id", params={"client_order_id": client_id}, missing=True
        )
        return {k: r[k] for k in self.ORDER_KEYS} if r else None

    def book(self):
        account, account_info = self.account()
        orders = self.request("/orders", params={"status": "all", "limit": 100})
        positions = self.request("/positions")
        fills = self.request("/account/activities/FILL", params={"page_size": 100})
        require(
            len(orders) < 100 and len(fills) < 100,
            "dedicated drill history exceeds bounded snapshot",
        )
        return {
            "account": account,
            "cash": account_info["cash"],
            "can_submit": account_info["status"] == "ACTIVE"
            and account_info["trading_blocked"] is False
            and account_info["account_blocked"] is False,
            "positions": {r["symbol"]: r["qty"] for r in positions},
            "orders": [{k: r[k] for k in self.ORDER_KEYS} for r in orders],
            "fills": [
                {k: r[k] for k in ("id", "order_id", "symbol", "side", "qty", "price")}
                for r in fills
            ],
        }

    def submit(self, order):
        # Independent last-moment check at the only paper submission boundary.
        book = self.book()
        require(
            not any(book[k] for k in ("positions", "orders", "fills")), "account no longer empty"
        )
        require(book["can_submit"], "paper account restricted")
        checked = intent(self.health(), book["cash"], datetime.now(UTC))
        require(
            checked.keys() == order.keys()
            and all(checked[k] == order[k] for k in checked if k != "limit_price")
            and Decimal(checked["limit_price"]) <= Decimal(order["limit_price"])
            and Decimal(order["limit_price"]) * QUANTITY
            <= min(MAX_NOTIONAL, Decimal(book["cash"])),
            "instruction or executable quote changed",
        )
        self.request("/orders", order=order)
