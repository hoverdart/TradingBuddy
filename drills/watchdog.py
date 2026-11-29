"""One-shot off-host heartbeat-loss rehearsal. Plain UDP challenge, isolated to the LAN drill."""

import argparse
import json
import multiprocessing
import os
import secrets
import signal
import socket
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

MISSED_SECONDS = 5


def monitor(bind, port, receiver_file):
    if receiver_file.exists():
        raise FileExistsError(receiver_file)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((bind, port))
        sock.settimeout(120)
        packet, peer = sock.recvfrom(256)
        msg = json.loads(packet)
        token = msg["run"]
        if len(token) != 32 or msg["seq"] != 0:
            raise ValueError("unexpected first pulse")
        boot = time.monotonic()
        seq = 0
        sock.sendto(b"armed", peer)
        last = boot
        while True:
            remaining = MISSED_SECONDS - (time.monotonic() - last)
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            try:
                packet, source = sock.recvfrom(256)
            except TimeoutError:
                break
            update = json.loads(packet)
            if source == peer and update["run"] == token and update["seq"] == seq + 1:
                seq += 1
                last = time.monotonic()
        alert = {
            "event": "ALERT_MISSING_MAC_HEARTBEAT",
            "observer": socket.gethostname(),
            "utc": datetime.now(UTC).isoformat(),
            "source": peer[0],
            "run": token,
            "pulses": seq + 1,
            "silence_seconds": round(time.monotonic() - last, 3),
        }
        with receiver_file.open("x") as out:
            print(json.dumps(alert), file=out, flush=True)
            os.fsync(out.fileno())
        print(json.dumps(alert), flush=True)
        sock.sendto(json.dumps(alert).encode(), peer)


def pulse(sock, run):
    for seq in range(120):
        sock.send(json.dumps({"run": run, "seq": seq}).encode())
        time.sleep(0.5)


def demonstrate(host, port):
    # The supervisor retains the socket for the Pi's receipt. Only the killed child emits pulses.
    ctx = multiprocessing.get_context("spawn")
    token = secrets.token_hex(16)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((host, port))
        sock.settimeout(12)
        emitter = ctx.Process(target=pulse, args=(sock, token))
        emitter.start()
        try:
            if sock.recv(256) != b"armed":
                raise ValueError("watchdog did not arm")
            time.sleep(1.7)
            emitter.kill()
            emitter.join(5)
            if emitter.exitcode != -signal.SIGKILL:
                raise ValueError("heartbeat emitter not killed")
            alert = json.loads(sock.recv(1024))
            if (
                alert["observer"].lower() != "sv-pi"
                or alert["run"] != token
                or alert["pulses"] < 3
                or alert["silence_seconds"] < MISSED_SECONDS
            ):
                raise ValueError("invalid off-host evidence")
            print(
                json.dumps(
                    {"emitter_exit": emitter.exitcode, "pi": sock.getpeername()[0], "alert": alert}
                )
            )
        finally:
            if emitter.is_alive():
                emitter.kill()
            emitter.join(5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["listen", "demonstrate"])
    parser.add_argument("address")
    parser.add_argument("port", type=int)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    if args.action == "listen":
        if not args.receipt:
            sys.exit("Pi requires a receipt path")
        monitor(args.address, args.port, args.receipt)
    else:
        demonstrate(args.address, args.port)
