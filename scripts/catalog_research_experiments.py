"""List research reports, local archive files and approved replay scenarios."""

import argparse
import json
from pathlib import Path

import yaml

from tradingbuddy.research.experiment_catalog import build_catalog


def catalog_html(catalog: dict, repo: Path, archive: Path) -> str:
    payload = {
        "catalog": catalog,
        "repository_url": repo.resolve().as_uri() + "/",
        "archive_url": archive.expanduser().resolve().as_uri() + "/",
    }
    embedded = json.dumps(payload, sort_keys=True, allow_nan=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("experiment_catalog.html").read_text(encoding="utf-8")
    return template.replace("__EXPERIMENT_CATALOG__", embedded, 1)


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", type=Path, default=repo / "data")
    parser.add_argument("--format", choices=("json", "html"), default="json")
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
        catalog = build_catalog(repo, args.archive_root, paths)
        if args.format == "html":
            print(catalog_html(catalog, repo, args.archive_root))
        else:
            print(json.dumps(catalog, indent=2))
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
