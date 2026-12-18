"""Every revision is immutable. Only the index and job reservations are projections."""

import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from tradingbuddy.data.access import _check

HOME = Path.home() / "Library/Application Support/TradingBuddy-research"
ET = ZoneInfo("America/New_York")
DEFAULTS = dict(minutes=45, documents=20, calls=30, rounds=3, paused=False, network=True)
KINDS = (
    "lead",
    "protocol",
    "proposal",
    "report",
    "question",
    "source",
    "fact",
    "attempt",
    "verdict",
    "hypothesis",
    "thesis",
    "job",
    "digest",
    "invocation",
    "settings",
    "answer",
    "coverage",
    "review",
    "watch",
    "check",
)


def utc():
    return datetime.now(UTC)


def stamp(t=None):
    d = t or utc()
    if d.tzinfo is None:
        raise ValueError("UTC offset required")
    return d.astimezone(UTC).isoformat(timespec="microseconds")


def canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(x):
    return hashlib.sha256(x if isinstance(x, bytes) else canonical(x).encode()).hexdigest()


def initialize(home=HOME):
    if _check(home) != home.absolute():
        raise ValueError("Research home must not be an alias")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if home.stat().st_mode & 0o077:
        raise ValueError("Private research directory required")
    with db(home) as c:
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS event(
          id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL,
          available TEXT NOT NULL, session TEXT NOT NULL, previous INTEGER REFERENCES event,
          fingerprint TEXT NOT NULL, body TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS history ON event(kind,name,id DESC);
        CREATE TRIGGER IF NOT EXISTS immutable BEFORE UPDATE ON event
          BEGIN SELECT RAISE(ABORT,'immutable'); END;
        CREATE TRIGGER IF NOT EXISTS retain BEFORE DELETE ON event
          BEGIN SELECT RAISE(ABORT,'immutable'); END;
        CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(title,summary);
        CREATE TABLE IF NOT EXISTS edge(
          child INTEGER REFERENCES event,parent INTEGER REFERENCES event,
          PRIMARY KEY(child,parent));
        CREATE INDEX IF NOT EXISTS children ON edge(parent);
        CREATE TABLE IF NOT EXISTS work(
          key TEXT PRIMARY KEY, state TEXT NOT NULL, attempt INTEGER NOT NULL, result INTEGER);
        """)


@contextmanager
def db(home=HOME):
    path = home / "memory.sqlite3"
    if _check(path) != path.absolute():
        raise ValueError("Unsafe journal path")
    c = sqlite3.connect(path, timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
    finally:
        c.close()


@contextmanager
def transaction(c):
    if c.in_transaction:
        yield
        return
    c.execute("BEGIN IMMEDIATE")
    try:
        yield
        c.commit()
    except BaseException:
        c.rollback()
        raise


def unpack(r):
    if r is None:
        return None
    d = dict(r)
    return {**json.loads(d.pop("body")), **d}


def latest(c, kind, name):
    return unpack(
        c.execute(
            "SELECT * FROM event WHERE kind=? AND name=? AND available<=? ORDER BY id DESC LIMIT 1",
            (kind, name, stamp()),
        ).fetchone()
    )


def put(c, kind, name, title, summary="", status="recorded", *, parents=(), **fields):
    if kind not in KINDS:
        raise ValueError(kind)
    refs = sorted(set(parents))
    payload = dict(title=title, summary=summary, status=status, parents=refs, **fields)
    fp = digest(payload)
    with transaction(c):
        prior = latest(c, kind, name)
        if prior and prior["fingerprint"] == fp:
            return prior["id"]
        now = utc()
        for i in refs:
            if not c.execute(
                "SELECT 1 FROM event WHERE id=? AND available<=?", (i, stamp(now))
            ).fetchone():
                raise ValueError("Missing or future input")
        row = c.execute(
            "INSERT INTO event(kind,name,available,session,previous,fingerprint,body) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                kind,
                name,
                stamp(now),
                str(now.astimezone(ET).date()),
                prior and prior["id"],
                fp,
                canonical(payload),
            ),
        ).lastrowid
        c.executemany("INSERT INTO edge VALUES(?,?)", [(row, i) for i in refs])
        c.execute("INSERT INTO search(rowid,title,summary) VALUES(?,?,?)", (row, title, summary))
        return row


def rows(c, kinds=KINDS, query="", at=None, history=False):
    if at and at > utc():
        raise ValueError("Future cutoff")
    params = [stamp(at), *kinds]
    marks = ",".join("?" for _ in kinds)
    sql = f"""WITH visible AS (SELECT *,row_number() OVER(
      PARTITION BY kind,name ORDER BY id DESC) AS rn
      FROM event WHERE available<=? AND kind IN ({marks}))
      SELECT id,kind,name,available,session,previous,fingerprint,body FROM visible WHERE """
    sql += "1" if history else "rn=1"
    if query.strip():
        words = re.findall(r"\w+", query)[:32]
        if not words:
            return []
        sql += " AND id IN (SELECT rowid FROM search WHERE search MATCH ?)"
        params.append(" OR ".join('"' + x + '"*' for x in words))
    return [unpack(r) for r in c.execute(sql + " ORDER BY id DESC", params)]


def settings(c):
    r = latest(c, "settings", "policy")
    return {**DEFAULTS, **(r["policy"] if r else {})}


def blob(home, body):
    key = digest(body)
    directory = home / "objects"
    directory.mkdir(exist_ok=True, mode=0o700)
    path = directory / key
    if _check(path) != path.absolute():
        raise ValueError("Unsafe evidence path")
    if not path.exists():
        temp = path.with_suffix(f".{os.getpid()}.part")
        with temp.open("xb") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(path)
    if digest(path.read_bytes()) != key:
        raise ValueError("Damaged evidence")
    return key


def reserve(c, key, title, parents):
    with transaction(c):
        prev = c.execute("SELECT * FROM work WHERE key=?", (key,)).fetchone()
        if prev and prev["state"] in ("complete", "running"):
            return None
        n = prev["attempt"] + 1 if prev else 1
        if n > 3:
            return None
        c.execute("INSERT OR REPLACE INTO work VALUES(?,?,?,NULL)", (key, "running", n))
        return put(c, "attempt", key, title, f"Attempt {n}", "running", parents=parents, number=n)


def finish(c, key, attempt, status, result):
    with transaction(c):
        current = latest(c, "attempt", key)
        if current["id"] != attempt or current["status"] != "running":
            raise ValueError("Lost reservation")
        c.execute("UPDATE work SET state=?,result=? WHERE key=?", (status, result, key))
        put(
            c,
            "attempt",
            key,
            current["title"],
            f"Attempt {current['number']}",
            status,
            parents=[attempt, result],
            number=current["number"],
        )


def recover(c):
    # Only called while holding the process-wide worker lock.
    with transaction(c):
        for r in c.execute("SELECT key FROM work WHERE state='running'").fetchall():
            a = latest(c, "attempt", r[0])
            fail = put(
                c,
                "review",
                r[0],
                "Interrupted verification",
                "Worker exited before publication",
                "incomplete",
                parents=[a["id"]],
            )
            finish(c, r[0], a["id"], "interrupted", fail)
        for j in rows(c, ["job"]):
            if j["status"] == "running":
                put(
                    c,
                    "job",
                    j["name"],
                    j["title"],
                    "Interrupted before publication",
                    "interrupted",
                    parents=[j["id"]],
                )
