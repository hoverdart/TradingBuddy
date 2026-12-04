"""Replay a private XLF futures quote receipt at 10:00 a.m. Eastern."""

import argparse
import base64
import json
import re
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Literal

from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from observe_xlf_futures_quote import ARCHIVE, DATASET, SCHEMA, canonical
from observe_xlf_fx_quote import cutoff_for
from pydantic import Field

from tradingbuddy.data.access import _check
from tradingbuddy.research.futures_quote_receipt import (
    F_MAYBE_BAD_BOOK,
    XLF_FUTURE,
    ReceiptFields,
    TimestampNs,
    epoch_ns,
    verify_futures_quote,
)
from tradingbuddy.research.xlf_basket_readiness import EASTERN

ATTEMPT = re.compile(r"[0-9]{8}T[0-9]{12}Z")
BOOK_FIELDS = (
    "rtype",
    "publisher_id",
    "instrument_id",
    "ts_event",
    "ts_recv",
    "flags",
    "bid_px_00",
    "ask_px_00",
    "bid_sz_00",
    "ask_sz_00",
)
MAPPING_TIMES = ("start_ts", "end_ts")
MAPPING_IDENTITY = ("stype_in", "stype_out", "stype_in_symbol", "stype_out_symbol")


class Frame(ReceiptFields):
    received_ns: TimestampNs
    available_ns: TimestampNs
    dbn: str


class Stream(ReceiptFields):
    version: Literal[1]
    sdk_version: str
    dbn_version: Literal[3]
    dataset: Literal["GLBX.MDP3"]
    stream_schema: Literal["mbp-1"] = Field(alias="schema")
    contract: str
    session_date_et: str
    cutoff_ns: TimestampNs
    requested_ns: TimestampNs
    ended_ns: TimestampNs
    checkpoint_ns: TimestampNs | None
    transport_status: Literal["connection_failed", "stream_interrupted", "cutoff_reached"]
    connected_at_checkpoint: bool
    received_dataset: str | None
    frames: list[Frame]
    callback_failures_ns: list[TimestampNs]


def replay_stream(raw, *, dbn, contract, cutoff, max_quote_age):
    envelope = json.loads(raw)
    manifest = envelope["stream"]
    digest = sha256(canonical(manifest)).hexdigest()
    if digest != envelope["sha256"]:
        raise ValueError("Futures stream checksum mismatch")
    stream = Stream.model_validate(manifest)
    cutoff_ns = epoch_ns(cutoff)
    session = cutoff.astimezone(EASTERN).date().isoformat()
    if (
        stream.contract != contract
        or stream.cutoff_ns != cutoff_ns
        or stream.session_date_et != session
    ):
        raise ValueError("Futures stream identity or cutoff mismatch")
    evidence = {"stream_sha256": digest, "frame_count": len(stream.frames)}
    if (
        stream.transport_status != "cutoff_reached"
        or not stream.connected_at_checkpoint
        or stream.checkpoint_ns is None
        or not 0 < stream.requested_ns < cutoff_ns <= stream.checkpoint_ns <= stream.ended_ns
    ):
        return {**evidence, "status": "transport_unverified"}
    if stream.received_dataset != DATASET:
        return {**evidence, "status": "session_dataset_unverified"}
    if any(stamp <= cutoff_ns for stamp in stream.callback_failures_ns):
        return {**evidence, "status": "callback_failed_by_cutoff"}

    mapping, book = None, None
    previous = stream.requested_ns
    for frame in stream.frames:
        if not previous <= frame.received_ns <= frame.available_ns <= stream.ended_ns:
            return {**evidence, "status": "invalid_stream_clocks"}
        previous = frame.available_ns
        if frame.available_ns > cutoff_ns:
            continue
        payload = base64.b64decode(frame.dbn, validate=True)
        decoder = dbn.DBNDecoder(has_metadata=False, input_version=stream.dbn_version)
        decoder.write(payload)
        records = decoder.decode()
        if len(records) != 1 or bytes(records[0]) != payload:
            raise ValueError("Expected one complete DBN record per frame")
        record = records[0]
        if isinstance(record, dbn.ErrorMsg) or (
            isinstance(record, dbn.SystemMsg) and record.code == dbn.SystemCode.SLOW_READER_WARNING
        ):
            return {**evidence, "status": "stream_error_by_cutoff"}
        if isinstance(record, dbn.SymbolMappingMsg):
            mapping = (
                {field: str(getattr(record, field)) for field in MAPPING_IDENTITY}
                | {field: int(getattr(record, field)) for field in MAPPING_TIMES}
                | {"instrument_id": record.instrument_id, "local_received_ns": frame.received_ns}
            )
            mapping_available = frame.available_ns
        elif isinstance(record, dbn.MBP1Msg):
            if record.flags & F_MAYBE_BAD_BOOK or (book and record.ts_event < book["ts_event"]):
                return {**evidence, "status": "book_continuity_unverified"}
            book = {field: int(getattr(record, field)) for field in BOOK_FIELDS}
            book["local_received_ns"] = frame.received_ns
            book_available = frame.available_ns

    if mapping is None or book is None:
        return {**evidence, "status": "mapping_or_book_missing_by_cutoff"}
    receipt = {
        "version": 1,
        "dataset": DATASET,
        "schema": SCHEMA,
        "mode": "live",
        "mapping": mapping,
        "book": book,
        "available_at_ns": max(mapping_available, book_available),
    }
    return {
        **evidence,
        **verify_futures_quote(
            canonical(receipt), contract=contract, cutoff=cutoff, max_quote_age=max_quote_age
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--contract", required=True)
    parser.add_argument("--max-quote-age-ms", required=True, type=int)
    parser.add_argument("--stream-attempt")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if not XLF_FUTURE.fullmatch(args.contract) or args.max_quote_age_ms < 1:
        parser.error("Expected an exact quarterly XAF contract and a positive quote age")
    try:
        root = _check(args.root, collection=True)
        cutoff = cutoff_for(args.session)
        if datetime.now(UTC) < cutoff:
            print(json.dumps({"cutoff_utc": cutoff.isoformat(), "status": "pending"}))
            return
        directory = safe_path(root / ARCHIVE / args.session.isoformat())
        age = timedelta(milliseconds=args.max_quote_age_ms)
        if args.stream_attempt:
            if not ATTEMPT.fullmatch(args.stream_attempt):
                raise ValueError("Expected the UTC stream attempt name")
            try:
                import databento_dbn as dbn
            except ImportError:
                parser.error("Run with uv run --with databento-dbn==0.76.0 to replay a DBN stream")
            raw = safe_path(directory / "stream" / f"{args.stream_attempt}.json").read_bytes()
            result = replay_stream(
                raw, dbn=dbn, contract=args.contract, cutoff=cutoff, max_quote_age=age
            )
        else:
            raw = safe_path(directory / "capture.json").read_bytes()
            result = verify_futures_quote(
                raw, contract=args.contract, cutoff=cutoff, max_quote_age=age
            )
    except (KeyError, OSError, OverflowError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
