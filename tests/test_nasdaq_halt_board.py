import base64
import json
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_nasdaq_halt_board as board  # noqa: E402

AT = datetime(2026, 12, 4, 15, tzinfo=UTC)
SECOND = timedelta(seconds=1)


def rss(*items):
    return (
        '<rss xmlns:ndaq="http://www.nasdaqtrader.com/"><channel>'
        f"<pubDate>Fri, 04 Dec 2026 15:00:00 GMT</pubDate>"
        f"<ndaq:numItems>{len(items)}</ndaq:numItems>{''.join(items)}</channel></rss>"
    ).encode()


def row(symbol, halt_time, *, market_name="Market", resumed_at="14:59:59"):
    return f"""<item>
        <ndaq:IssueSymbol>{symbol}</ndaq:IssueSymbol>
        <ndaq:{market_name}>P</ndaq:{market_name}>
        <ndaq:ReasonCode>LUDP</ndaq:ReasonCode><ndaq:HaltDate>12/04/2026</ndaq:HaltDate>
        <ndaq:HaltTime>{halt_time}</ndaq:HaltTime><ndaq:ResumptionDate>12/04/2026</ndaq:ResumptionDate>
        <ndaq:ResumptionQuoteTime>09:57:00</ndaq:ResumptionQuoteTime>
        <ndaq:ResumptionTradeTime>{resumed_at}</ndaq:ResumptionTradeTime></item>"""


def save(root, body, requested, received, *, corrupt=False):
    path = root / f"{requested:%Y%m%dT%H%M%S%fZ}.json"
    path.write_text(
        json.dumps(
            {
                "endpoint": board.ENDPOINT,
                "request": board.PARAMETERS,
                "requested_at_utc": requested.isoformat(),
                "received_at_utc": received.isoformat(),
                "http_status": 200,
                "transport_error": None,
                "body_sha256": "wrong" if corrupt else sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode(),
            }
        )
    )
    return path


def test_current_market_tag_and_public_schedule_cannot_clear_exchange_status(tmp_path):
    body = rss(row("XLF", "09:55:00.123", resumed_at="09:59:59"), row("DEMO", "09:58:00"))
    save(tmp_path, body, AT - SECOND, AT)
    empty = board.audit(tmp_path, AT - SECOND)
    assert empty["matching_notices"] == []
    observed = board.audit(tmp_path, AT)
    assert observed["invalid_attempts"] == []
    assert observed["snapshots"][0]["halts_by_event_date_et"] == {"2026-12-04": 2}
    (notice,) = observed["matching_notices"]
    assert notice["symbol"] == "XLF" and notice["market"] == "P"
    assert notice["halt_event_at_utc"] == "2026-12-04T14:55:00.123000+00:00"
    assert notice["scheduled_trading_at_utc"] == "2026-12-04T14:59:59+00:00"
    assert observed["exchange_status_receipt"] == "unverified"
    save(tmp_path, rss(), AT + timedelta(minutes=2), AT + timedelta(minutes=2) + SECOND)
    later = board.audit(tmp_path, AT + timedelta(minutes=3))
    assert later["matching_notices"] == [notice]
    assert later["exchange_status_receipt"] == "unverified"


def test_replay_reports_future_halt_events_without_using_them(tmp_path):
    save(tmp_path, rss(row("SPY", "10:02:00", market_name="Mkt")), AT - SECOND, AT)
    report = board.audit(tmp_path, AT)
    assert report["snapshots"][0]["notices_with_future_halt_time"] == 1
    assert report["matching_notices"] == []
    save(tmp_path, rss(), AT, AT + SECOND, corrupt=True)
    assert board.audit(tmp_path, AT)["invalid_attempts"] == []
    after = board.audit(tmp_path, AT + SECOND)
    assert (
        after["invalid_attempts"][0]["reason"] == "Nasdaq halt board receipt provenance disagrees"
    )


def test_capture_leaves_a_full_minute_between_requests(tmp_path, monkeypatch):
    class Clock(datetime):
        current = AT

        @classmethod
        def now(cls, _tz):
            return cls.current

    calls = []

    def get(url, *, params, timeout, allow_redirects):
        calls.append((url, params, timeout, allow_redirects))
        return SimpleNamespace(status_code=200, content=rss())

    monkeypatch.setattr(board, "datetime", Clock)
    monkeypatch.setattr(board.requests, "get", get)
    board.capture(tmp_path)
    Clock.current = AT + timedelta(seconds=59)
    with pytest.raises(ValueError, match="at least one minute apart"):
        board.capture(tmp_path)
    Clock.current = AT + timedelta(minutes=1)
    board.capture(tmp_path)
    assert calls == [(board.ENDPOINT, board.PARAMETERS, (4, 8), False)] * 2
