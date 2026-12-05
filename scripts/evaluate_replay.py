"""Verify or evaluate one approved replay split after the offline protocol is frozen."""

import argparse
import json
from datetime import datetime
from decimal import DecimalException
from pathlib import Path

from tradingbuddy.data.access import _check
from tradingbuddy.evaluation import PRIMARY, evaluate_approved, verify_approved_inputs
from tradingbuddy.reports import replay_markdown
from tradingbuddy.research.replay_evidence import verify_execution_evidence
from tradingbuddy.research.replay_fill_trace import FillTraceRequest


def _trace_html(receipt: dict, key: str, template_name: str, placeholder: str) -> str:
    sources = receipt["source_verification"]
    payload = {
        "split": receipt["split"],
        "report_sha256": receipt["report_sha256"],
        "snapshot_manifest_sha256": receipt["snapshot_manifest_sha256"],
        "approval_sha256": sources["approval_sha256"],
        "availability_basis": sources["availability_basis"],
        "primary_slippage_bps": PRIMARY,
        "trace": sources[key],
    }
    template = Path(__file__).with_name(template_name).read_text(encoding="utf-8")
    serialized = json.dumps(payload, allow_nan=False, sort_keys=True).replace("<", "\\u003c")
    return template.replace(placeholder, serialized, 1)


def fill_trace_html(receipt: dict) -> str:
    return _trace_html(receipt, "fill_trace", "verified_replay_fill.html", "__FILL_TRACE__")


def entry_trace_html(receipt: dict) -> str:
    return _trace_html(
        receipt, "entry_explanations", "verified_replay_entry.html", "__ENTRY_TRACE__"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("exploration", "validation"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="new report directory")
    mode.add_argument("--verify-inputs", action="store_true", help="print a data checks receipt")
    mode.add_argument(
        "--verify-evidence", type=Path, help="verify execution evidence in replay.json"
    )
    parser.add_argument(
        "--verify-sources",
        action="store_true",
        help="also match saved evidence to the approved split",
    )
    parser.add_argument(
        "--wash-sale-as-of",
        type=datetime.fromisoformat,
        help="add simulated purchase-review flags at an offset-aware ISO cutoff",
    )
    entry = parser.add_mutually_exclusive_group()
    entry.add_argument(
        "--explain-entry-at",
        type=datetime.fromisoformat,
        help="explain the saved entry decision at an offset-aware ISO minute cutoff",
    )
    entry.add_argument(
        "--explain-entry-between",
        type=datetime.fromisoformat,
        nargs=2,
        metavar=("START", "END"),
        help="explain every minute in one approved session between two offset-aware ISO cutoffs",
    )
    parser.add_argument("--trace-fill-id", help="trace both legs linked to a saved fill ID")
    parser.add_argument(
        "--trace-fill-as-of",
        type=datetime.fromisoformat,
        help="show fill evidence visible at this offset-aware ISO cutoff",
    )
    parser.add_argument(
        "--format",
        choices=("json", "html"),
        default="json",
        help="use HTML to browse a verified fill trace or entry explanation locally",
    )
    parser.add_argument("--trend-challenger", action="store_true")
    parser.add_argument(
        "--include-execution-evidence",
        action="store_true",
        help="include the source observations, intents, and fills in replay.json",
    )
    args = parser.parse_args()
    if args.output is None and args.trend_challenger:
        parser.error("--trend-challenger requires --output")
    if args.output is None and args.include_execution_evidence:
        parser.error("--include-execution-evidence requires --output")
    if args.verify_sources and args.verify_evidence is None:
        parser.error("--verify-sources requires --verify-evidence")
    if args.wash_sale_as_of is not None and not args.verify_sources:
        parser.error("--wash-sale-as-of requires --verify-sources")
    if args.explain_entry_at is not None and not args.verify_sources:
        parser.error("--explain-entry-at requires --verify-sources")
    if args.explain_entry_between is not None and not args.verify_sources:
        parser.error("--explain-entry-between requires --verify-sources")
    if (args.trace_fill_id is None) != (args.trace_fill_as_of is None):
        parser.error("--trace-fill-id and --trace-fill-as-of must be used together")
    if args.trace_fill_id is not None and not args.verify_sources:
        parser.error("fill trace requires --verify-sources")
    entry_requested = args.explain_entry_at is not None or args.explain_entry_between is not None
    if args.format == "html" and (args.trace_fill_id is not None) == entry_requested:
        parser.error("--format html requires exactly one fill trace or entry explanation")
    try:
        if args.verify_evidence is not None:
            saved = _check(args.verify_evidence, collection=True)
            receipt = verify_execution_evidence(
                saved.read_bytes(),
                split=args.split,
                verify_sources=args.verify_sources,
                wash_sale_as_of=args.wash_sale_as_of,
                explain_entry_at=args.explain_entry_at,
                explain_entry_between=(
                    tuple(args.explain_entry_between)
                    if args.explain_entry_between is not None
                    else None
                ),
                fill_trace=(
                    FillTraceRequest(fill_id=args.trace_fill_id, as_of=args.trace_fill_as_of)
                    if args.trace_fill_id is not None
                    else None
                ),
            )
            if args.format == "json":
                print(json.dumps(receipt, indent=2))
            elif args.trace_fill_id is not None:
                print(fill_trace_html(receipt))
            else:
                print(entry_trace_html(receipt))
            return
        if args.verify_inputs:
            print(json.dumps(verify_approved_inputs(args.split), indent=2))
            return
        output = _check(args.output, collection=True)
        if output.exists():
            parser.error("output directory already exists")
        report = evaluate_approved(
            args.split,
            trend_challenger=args.trend_challenger,
            include_execution_evidence=args.include_execution_evidence,
        )
    except (RuntimeError, ValueError, OSError, KeyError, DecimalException) as error:
        parser.error(str(error))
    output.mkdir()
    (output / "replay.json").write_text(json.dumps(report, indent=2) + "\n")
    (output / "replay.md").write_text(replay_markdown(report))


if __name__ == "__main__":
    main()
