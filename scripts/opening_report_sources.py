"""Fingerprints for the code that builds and replays IEX opening status receipts."""

from hashlib import sha256
from importlib import import_module
from importlib.metadata import version
from pathlib import Path
from platform import python_implementation, python_version

from tradingbuddy.data.snapshots import sha256 as file_sha256

REPORTER = "check_iex_opening_availability"
DECISION_SOURCES = (REPORTER, "verify_alpaca_stream", "opening_decision_trace")
REPLAY_SOURCES = (
    "probe_alpaca_stream",
    "opening_quote_clock",
    "opening_receipt_publication",
    "check_sector_data_pilot",
    "quote_update_cadence",
    "buddycore.bars",
    "buddycore.clock",
    "buddycore.contracts",
    "tradingbuddy.data.access",
    "tradingbuddy.data.calendar",
    "tradingbuddy.features",
    "tradingbuddy.research.alpaca_bar_revisions",
    "tradingbuddy.research.alpaca_status_projection",
    "tradingbuddy.research.alpaca_trade_window",
    "tradingbuddy.research.quote_price_agreement",
)
REPLAY_PACKAGES = (
    "exchange-calendars",
    "numpy",
    "pandas",
    "pydantic",
    "pydantic-core",
    "tzdata",
)


def module_source_sha256(name: str) -> str:
    return file_sha256(Path(import_module(name).__file__))


def reporter_sources(reporter: Path) -> dict[str, str]:
    return {
        REPORTER: file_sha256(reporter),
        **{name: module_source_sha256(name) for name in (*DECISION_SOURCES[1:], *REPLAY_SOURCES)},
    }


def decision_code_version(sources: dict[str, str]) -> str:
    return sha256(":".join(sources[name] for name in DECISION_SOURCES).encode()).hexdigest()


def reporter_runtime() -> dict[str, str]:
    return {
        "python": f"{python_implementation()} {python_version()}",
        **{package: version(package) for package in REPLAY_PACKAGES},
    }
