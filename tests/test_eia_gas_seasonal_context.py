import base64
import importlib
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.research.registration import publish


@pytest.fixture
def context(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_eia_gas_seasonal_context")


def test_seasonal_audit_withholds_late_and_incomplete_weather(context, monkeypatch, tmp_path):
    week = date(2026, 12, 4)
    days = context.weekdays(week)
    clock = datetime(2026, 12, 5, 23, tzinfo=UTC)
    normal = "|".join(day.strftime("%m%d") for day in days)
    observed = "|".join(day.strftime("%Y%m%d") for day in days[:-1])
    header = (
        "Product: Daily Heating Degree Days\n"
        "Regions: CPC::Regions::CensusDivisions\n"
        "Weights: Utility Gas\n"
    )
    weather_bodies = {
        "noaa-normal": (header + f"Region|{normal}\nCONUS|21|22|23|24|25|26|27\n").encode(),
        "noaa-observed-2026": (header + f"Region|{observed}\nCONUS|22|23|24|25|26|27\n").encode(),
    }
    workbook_url = context.endpoint(context.WORKBOOK, product=context.PRODUCT)
    inputs = {
        "noaa-normal": (f"{context.NOAA}climatology/1981-2010/{context.NOAA_FILE}", clock),
        "noaa-observed-2026": (
            f"{context.NOAA}2026/{context.NOAA_FILE}",
            clock + timedelta(seconds=1),
        ),
        "eia-five-year-workbook": (workbook_url, clock),
    }
    for name, (url, received) in inputs.items():
        body = weather_bodies.get(name, b"test workbook")
        publish(
            tmp_path / f"{name}.json",
            {
                "url": url,
                "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
                "received_at_utc": received.isoformat(),
                "http_status": 200,
                "error": None,
                "redirect_endpoint": None,
                "body_sha256": sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode(),
            },
        )

    def workbook(_body, *, sheet_name, **_kwargs):
        assert sheet_name == "ngsstats 2026 (2021-2025)"
        return pd.DataFrame(
            [
                ["", "", ""],
                ["", "5-Year Average (2021-2025)", ""],
                ["Report Date", " East", "Total Lower 48"],
                [pd.Timestamp("2026-11-27"), 1000, 3738],
                [pd.Timestamp("2026-12-04"), 999, 3642],
            ],
            dtype=object,
        )

    monkeypatch.setattr(context.pd, "read_excel", workbook)
    cutoff = clock + timedelta(seconds=1)
    previous = context.audit(tmp_path, week, cutoff - timedelta(microseconds=1))
    assert previous["gas_weighted_heating_weather"]["status"] == "not_received_by_cutoff"
    report = context.audit(tmp_path, week, cutoff)
    assert report["storage_normal"]["change_in_five_year_average_stocks_bcf"] == -96
    weather = report["gas_weighted_heating_weather"]
    assert weather["status"] == "incomplete_week"
    assert weather["missing_observed_dates"] == ["2026-12-04"]
    assert "observed_heating_degree_days" not in weather

    calls = []

    def capture(archive, urls):
        assert archive == tmp_path
        assert urls == {name: source[0] for name, source in inputs.items()}
        calls.append("captured")

    def current_clock():
        assert calls == ["captured"]
        return cutoff

    monkeypatch.setattr(context, "capture", capture)
    monkeypatch.setattr(context, "now_utc", current_clock)
    assert context.audit(tmp_path, week, fetch=True) == report
