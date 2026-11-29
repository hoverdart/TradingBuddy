"""Evaluate one approved replay split after the offline protocol is frozen."""

import argparse
import json
from pathlib import Path

from tradingbuddy.evaluation import evaluate_approved
from tradingbuddy.reports import replay_markdown


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("exploration", "validation"))
    parser.add_argument("--output", type=Path, required=True, help="new report directory")
    parser.add_argument("--trend-challenger", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output directory already exists")
    try:
        report = evaluate_approved(args.split, trend_challenger=args.trend_challenger)
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        parser.error(str(error))
    args.output.mkdir()
    (args.output / "replay.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.output / "replay.md").write_text(replay_markdown(report))


if __name__ == "__main__":
    main()
