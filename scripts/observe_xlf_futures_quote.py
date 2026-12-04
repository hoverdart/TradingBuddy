"""Record one prospective XAF subscription and its local callback clocks."""

import argparse
import base64
import json
import os
import time
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from observe_xlf_fx_quote import cutoff_for

from tradingbuddy.data.access import _check
from tradingbuddy.research.futures_quote_receipt import XLF_FUTURE, epoch_ns
from tradingbuddy.research.registration import publish

DATASET = "GLBX.MDP3"
SCHEMA = "mbp-1"
ARCHIVE = Path("data/quarantine/xlf-futures-receipt-v1")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def capture(client, *, contract, cutoff_ns, bento_error):
    frames, callback_failures = [], []

    def record(message):
        received = time.time_ns()
        encoded = base64.b64encode(bytes(message)).decode("ascii")
        frames.append({"received_ns": received, "available_ns": time.time_ns(), "dbn": encoded})

    def callback_error(_error):
        callback_failures.append(time.time_ns())

    client.add_callback(record, callback_error)
    requested = time.time_ns()
    if requested >= cutoff_ns:
        raise ValueError("The subscription must start before the cutoff")

    checkpoint, connected, received_dataset, status = None, False, None, "connection_failed"
    try:
        client.subscribe(
            dataset=DATASET,
            schema=SCHEMA,
            symbols=contract,
            stype_in="raw_symbol",
            start=None,
            snapshot=False,
        )
        client.start()
        time.sleep(max(0, (cutoff_ns - time.time_ns()) / 1e9))
        checkpoint = time.time_ns()
        connected = client.is_connected()
        metadata = client.metadata
        received_dataset = str(metadata.dataset) if metadata is not None else None
        status = "cutoff_reached" if connected and checkpoint >= cutoff_ns else "stream_interrupted"
    except (bento_error, OSError, ValueError):
        status = "connection_failed"
    finally:
        if client.is_connected():
            client.terminate()
        try:
            client.block_for_close(timeout=5)
        except (bento_error, ValueError):
            status = "connection_failed"

    return {
        "requested_ns": requested,
        "checkpoint_ns": checkpoint,
        "ended_ns": time.time_ns(),
        "transport_status": status,
        "connected_at_checkpoint": connected,
        "received_dataset": received_dataset,
        "frames": frames,
        "callback_failures_ns": callback_failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--contract", required=True)
    parser.add_argument("--lead-seconds", required=True, type=int)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if not XLF_FUTURE.fullmatch(args.contract) or args.lead_seconds < 1:
        parser.error("Expected an exact quarterly XAF contract and a positive capture lead")
    if not os.environ.get("DATABENTO_API_KEY"):
        parser.error("DATABENTO_API_KEY is required for the subscribed live data feed")
    try:
        import databento as db
        import databento_dbn as dbn
    except ImportError:
        parser.error("Run with uv run --with databento==0.92.0")

    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        cutoff = cutoff_for(args.session)
        lead = timedelta(seconds=args.lead_seconds)
        delay = (cutoff - lead - datetime.now(UTC)).total_seconds()
        if delay > 0:
            time.sleep(delay)
        attempt = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        path = safe_path(root / ARCHIVE / args.session.isoformat() / "stream" / f"{attempt}.json")
        client = db.Live(reconnect_policy="none", slow_reader_behavior="warn")
        collected = capture(
            client, contract=args.contract, cutoff_ns=epoch_ns(cutoff), bento_error=db.BentoError
        )
        manifest = {
            **collected,
            "version": 1,
            "sdk_version": version("databento"),
            "dbn_version": dbn.DBN_VERSION,
            "dataset": DATASET,
            "schema": SCHEMA,
            "contract": args.contract,
            "session_date_et": args.session.isoformat(),
            "cutoff_ns": epoch_ns(cutoff),
        }
        checksum = sha256(canonical(manifest)).hexdigest()
        publish(path, {"stream": manifest, "sha256": checksum})
    except (OSError, OverflowError, ValueError) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "attempt": attempt,
                "status": collected["transport_status"],
                "frame_count": len(collected["frames"]),
                "sha256": checksum,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
