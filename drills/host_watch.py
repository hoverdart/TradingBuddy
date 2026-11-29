"""Linux host reachability monitor for the SV Pi. Stores transitions on the observer."""

import argparse
import json
import os
import socket
import sqlite3
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

TARGET = "SVs-Mac-Pro.local"
LOSS_SECONDS = 5
POLL_SECONDS = 2


def reachable(interface):
    command = ["/usr/bin/ping", "-4", "-n", "-c", "1", "-W", "1"]
    if interface:
        command.extend(["-I", interface])
    try:
        result = subprocess.run([*command, TARGET], capture_output=True, timeout=3, check=False)
    except subprocess.TimeoutExpired:
        return False, "probe timeout"
    return result.returncode == 0, f"ping exit {result.returncode}"


class Watch:
    def __init__(self, db, interface):
        self.db = db
        self.interface = interface
        self.missing_since = None
        db.execute("PRAGMA synchronous=FULL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, record TEXT NOT NULL)"
        )
        last = db.execute("SELECT record FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        self.state = json.loads(last[0])["state"] if last else "unknown"

    def observe(self, up, detail, started, now):
        if up:
            self.missing_since = None
            state = "reachable"
        else:
            if self.missing_since is None:
                self.missing_since = started
            if now - self.missing_since < LOSS_SECONDS:
                return
            state = "unreachable"
        if self.state == state:
            return
        event = "ALERT_MAC_UNREACHABLE"
        if up:
            event = "MAC_REACHABILITY_RESTORED" if self.state == "unreachable" else "MAC_REACHABLE"
        record = {
            "event": event,
            "state": state,
            "utc": datetime.now(UTC).isoformat(),
            "observer": socket.gethostname(),
            "target": TARGET,
            "interface": self.interface or "auto",
            "detail": detail,
            "failed_probe_seconds": round(now - self.missing_since, 3) if not up else 0,
        }
        line = json.dumps(record, sort_keys=True)
        with self.db:
            self.db.execute("INSERT INTO events(record) VALUES (?)", (line,))
        self.state = state
        print(line, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    args.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with sqlite3.connect(args.database) as db:
        watch = Watch(db, os.environ.get("TRADINGBUDDY_PROBE_INTERFACE"))
        while True:
            started = time.monotonic()
            up, detail = reachable(watch.interface)
            watch.observe(up, detail, started, time.monotonic())
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
