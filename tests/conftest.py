from datetime import datetime, timedelta

import pytest

from buddycore.contracts import Bar, MarketObservation


@pytest.fixture
def observation():
    def make(start="2026-11-27T17:59:00+00:00", delay=0):
        begin = datetime.fromisoformat(start)
        end = begin + timedelta(minutes=1)
        return MarketObservation(
            event_time=begin,
            available_at=end + timedelta(seconds=delay),
            session_date=begin.astimezone(
                __import__("zoneinfo").ZoneInfo("America/New_York")
            ).date(),
            instrument_id="TEST",
            symbol="TEST",
            feed="synthetic",
            exchange_timestamp=begin,
            received_time=None,
            retrieval_time=end,
            availability_basis="historical_bar_end_assumption",
            vendor_response_hash="fixture",
            adjustment="raw",
            bar=Bar(start=begin, end=end, open=100, high=101, low=99, close=100, volume=1),
        )

    return make


@pytest.fixture(autouse=True)
def deny_real_network(monkeypatch):
    import requests

    def forbidden(*args, **kwargs):
        pytest.fail("Tests must not access the network; inject a synthetic transport")

    monkeypatch.setattr(requests.Session, "request", forbidden)
