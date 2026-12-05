"""List research reports, local archive files and approved replay scenarios."""

import argparse
import json
from pathlib import Path

import yaml

from tradingbuddy.research.experiment_catalog import build_catalog


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", type=Path, default=repo / "data")
    parser.add_argument(
        "--replay",
        type=Path,
        action="append",
        default=[],
        help="include the scenario matrix from a saved report inside the archive root",
    )
    args = parser.parse_args()
    try:
        paths = tuple(path.expanduser().absolute() for path in args.replay)
        print(json.dumps(build_catalog(repo, args.archive_root, paths), indent=2))
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
