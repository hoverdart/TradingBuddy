"""Path guards: analysis cannot open holdout or unapproved collection snapshots."""

from pathlib import Path

import pandas as pd


class RestrictedDataError(ValueError):
    pass


def _check(path: Path, *, collection: bool = False) -> Path:
    resolved = path.expanduser().resolve()
    prohibited = {"holdout"} if collection else {"holdout", "quarantine"}
    if prohibited.intersection(path.parts) or prohibited.intersection(resolved.parts):
        raise RestrictedDataError(f"Restricted dataset path: {path}")
    return resolved


def checked_files(path: Path, *, collection: bool = False) -> list[Path]:
    root = _check(path, collection=collection)
    if root.is_file():
        return [root]
    files = []
    # Check every descendant before any content is read, including symlink targets.
    for item in root.rglob("*"):
        safe = _check(item, collection=collection)
        if item.is_symlink() and safe.is_dir():
            raise RestrictedDataError("Directory symlinks cannot be traversed by dataset loaders")
        if safe.is_file() and safe.suffix == ".parquet":
            files.append(safe)
    return sorted(files)


def load_analysis(path: Path) -> pd.DataFrame:
    files = checked_files(path)
    return (
        pd.concat([pd.read_parquet(file) for file in files], ignore_index=True)
        if files
        else pd.DataFrame()
    )


def load_collection(path: Path) -> pd.DataFrame:
    """Quality/screen inputs before approved relocation; never opens holdout."""
    files = checked_files(path, collection=True)
    return (
        pd.concat([pd.read_parquet(file) for file in files], ignore_index=True)
        if files
        else pd.DataFrame()
    )
