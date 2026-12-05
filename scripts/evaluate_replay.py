"""Verify or evaluate one approved replay split after the offline protocol is frozen."""

import argparse
import json
from pathlib import Path

from tradingbuddy.evaluation import evaluate_approved, verify_approved_inputs
from tradingbuddy.reports import replay_markdown


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("exploration", "validation"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="new report directory")
    mode.add_argument("--verify-inputs", action="store_true", help="print a data checks receipt")
    parser.add_argument("--trend-challenger", action="store_true")
    args = parser.parse_args()
    if args.verify_inputs and args.trend_challenger:
        parser.error("--trend-challenger requires --output")
    if args.output is not None and args.output.exists():
        parser.error("output directory already exists")
    try:
        if args.verify_inputs:
            print(json.dumps(verify_approved_inputs(args.split), indent=2))
            return
        report = evaluate_approved(args.split, trend_challenger=args.trend_challenger)
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        parser.error(str(error))
    args.output.mkdir()
    (args.output / "replay.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.output / "replay.md").write_text(replay_markdown(report))


if __name__ == "__main__":
    main()
