"""Read committed SQLite state and let SQLite recover interrupted writes."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager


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
