"""Publish initialized journals and read committed SQLite state."""

import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def stage_new_journal(path: Path) -> Iterator[Path]:
    """Publish a closed, fully initialized SQLite file without replacing an existing journal."""
    with TemporaryDirectory(prefix=".journal-init-", dir=path.parent) as temporary:
        staged = Path(temporary) / "journal.sqlite3"
        staged.touch(mode=0o600, exist_ok=False)
        yield staged
        directory_flag = getattr(os, "O_DIRECTORY", None)
        fd = (
            os.open(path.parent, os.O_RDONLY | directory_flag)
            if directory_flag is not None
            else None
        )
        try:
            os.link(staged, path)
            if fd is not None:
                os.fsync(fd)
        finally:
            if fd is not None:
                os.close(fd)


@contextmanager
def committed_snapshot(
    connect: Callable[[str], sqlite3.Connection],
) -> Iterator[sqlite3.Connection]:
    """Open a snapshot, retrying writable only when SQLite requires rollback."""

    def begin(mode: str) -> sqlite3.Connection:
        connection = connect(mode)
        try:
            connection.execute("BEGIN")
            # BEGIN is deferred. Reading the schema acquires the snapshot or reports a hot journal.
            connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()
        except sqlite3.Error:
            connection.close()
            raise
        return connection

    try:
        connection = begin("ro")
    except sqlite3.OperationalError as error:
        if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_READONLY_ROLLBACK:
            raise
        connection = begin("rw")
    with closing(connection):
        yield connection
