import base64
import importlib
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_g19_release")


def test_g19_requires_printed_clock_and_values_to_corroborate_bad_html_year(observer, monkeypatch):
    audit = importlib.import_module("audit_g19_vintages")
    release = datetime(2026, 3, 6, 15, tzinfo=audit.EASTERN)
    html = b"""
      <div class="dates">Release Date<sup>*</sup>: March 6, 2026</div><h4>January 2026</h4>
      <p>Seasonally adjusted. Billions of dollars except as noted.</p>
      <table title="Consumer Credit Outstanding">
        <tr><td></td><th id="Y" colspan="2">2025</th></tr>
        <tr><td></td><th id="D" headers="Y">Dec<sup>r</sup></th>
        <th id="J" headers="missing">Jan<sup>p</sup></th></tr>
        <tr><th id="G">Total percent change <span>(annual rate)</span><sup>2</sup></th></tr>
        <tr><th id="R" headers="G">Revolving</th><td headers="Y D G R">11.3</td>
        <td headers="missing J G R">4.3</td></tr>
        <tr><th id="F">Total flow <span>(annual rate)</span><sup>2</sup></th></tr>
        <tr><th id="V" headers="F">Revolving</th><td headers="Y D F V">148.7</td>
        <td headers="missing J F V">56.5</td></tr>
      </table>"""
    pdf_text = """G.19 Consumer Credit For release at 3 p.m. (Eastern Time)
    January 2026 March 6, 2026
    Consumer Credit Outstanding1
    Seasonally adjusted. Billions of dollars except as noted.
    2025 2026
    Decr Janp
    Total percent change (annual rate)2 6.0 1.9
       Revolving 11.3 4.3
    Total flow (annual rate)2,4 302.4 96.6
       Revolving 148.7 56.5
    Total outstanding 5,106.6 5,114.7
       Revolving 1,324.3 1,329.0
    """
    page = SimpleNamespace(rotation=0, extract_text=lambda **_: pdf_text)
    monkeypatch.setattr(audit, "PdfReader", lambda _: SimpleNamespace(pages=[page]))
    result = audit.corroborate(html, b"fixture", release)
    assert result["html_year_headers"]["current"] == {
        "expected_year": "2026",
        "displayed_year": "2025",
        "linked_year": None,
    }
    assert result["annualized_growth_percent"] == {"current": "4.3", "prior": "11.3"}
    assert result["annualized_flow_billions"] == {"current": "56.5", "prior": "148.7"}
    with pytest.raises(ValueError, match="HTML and PDF disagree"):
        audit.corroborate(html.replace(b">56.5<", b">56.0<"), b"fixture", release)
    with pytest.raises(ValueError, match="release time differs"):
        audit.corroborate(html, b"fixture", release + timedelta(hours=1))


def test_g19_capture_preserves_failed_poll_and_gates_success_on_publication(
    observer, tmp_path, monkeypatch
):
    publication = importlib.import_module("opening_receipt_publication")
    primary, backup = observer.SLOTS.values()
    tick = timedelta(microseconds=1)
    clock = primary
    calls = []

    def get(url, **kwargs):
        nonlocal clock
        requested = clock
        clock += tick
        calls.append(url)
        body = b"synthetic edition"
        return {
            "url": url,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": clock.isoformat(),
            "http_status": 404 if requested < backup and url.endswith(".pdf") else 200,
            "error": None,
            "body": base64.b64encode(body).decode(),
            "body_sha256": sha256(body).hexdigest(),
        }

    monkeypatch.setattr(observer, "request", get)
    monkeypatch.setattr(observer, "corroborate", lambda *_: {"reference_month": "2026-10"})
    monkeypatch.setattr(publication, "now_utc", lambda: clock + tick)
    folder = tmp_path.resolve() / "pilot"
    assert not observer.run_due(folder, primary - tick)
    assert observer.run_due(folder, primary)
    assert observer.run_due(folder, primary + tick)
    first = observer.replay(folder, clock + tick)["attempts"]["plus-1m"]
    assert first["status"] == "source_unavailable"
    assert first["failures"] == {"dated-pdf": "HTTP 404"}
    assert set(first["receipt_sha256"]) == {"dated-html", "dated-pdf"}
    clock = backup
    assert observer.run_due(folder, backup)
    assert len(calls) == 4
    assert observer.replay(folder, clock)["attempts"]["plus-6m"]["status"] == "capture_unpublished"
    result = observer.replay(folder, clock + tick)["attempts"]["plus-6m"]
    assert result["status"] == "verified"
    assert result["available_at_utc"] == (clock + tick).isoformat()
