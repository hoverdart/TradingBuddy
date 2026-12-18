import ast
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from buddy.api import create
from buddy.discovery import SEC, discover, parse, request, safe
from buddy.evidence import catalog, record
from buddy.journal import (
    DEFAULTS,
    blob,
    db,
    digest,
    initialize,
    latest,
    put,
    reserve,
    rows,
    stamp,
    utc,
)
from buddy.model import MODEL
from buddy.research import QUESTIONS, exclusive, run
from fastapi.testclient import TestClient


@pytest.fixture
def home(tmp_path):
    base = tmp_path.resolve() / "workspace"
    initialize(base)
    seed_margin(base)
    return base


def seed_margin(base):
    with db(base) as c:
        put(c, "lead", "C19", "Margins", "Bank margins")
        sample(c)
        record(
            c,
            "C19",
            "2025-Q1",
            "Quarter-over-quarter change (basis points)",
            dict(status="verified", value=1),
            [dict(receipt_sha256="b" * 64, available_at_utc=stamp(), value=1)],
            utc(),
        )


def sample(c, value="increased", sha="a"):
    citation = dict(receipt_sha256=sha * 64, available_at_utc=stamp(), value=value)
    record(
        c,
        "C19",
        "2025-Q1",
        "Quarter-over-quarter direction",
        dict(status="verified", value=value),
        [citation],
        utc(),
    )


class Fake:
    def __init__(self):
        self.calls = []
        self.wrong_id = False

    @contextmanager
    def start(self, home):
        yield self

    def reason(self, req, seconds):
        content = req["messages"][1]["content"]
        self.calls.append(content)
        fields = ast.literal_eval(content.split("Fields: ")[-1])
        result = dict(
            interpretation="A change in composition could affect this observation.",
            alternative="Seasonal factors could influence the observation.",
            investigate="Inspect the methods behind this release.",
            invalidate_if="A conflicting receipt would invalidate this interpretation.",
            evidence_ids=[-1 if self.wrong_id else fields[0]["id"]],
        )
        if "decision" in req["response_format"]["schema"]["properties"]:
            result.pop("interpretation")
            result.update(decision="accept", rationale="The proposed mechanism is conditional.")
        return dict(
            model=MODEL,
            choices=[dict(finish_reason="stop", message=dict(content=json.dumps(result)))],
        )


def cycle(home, fake, **options):
    return run(home, engine=fake.start, refresh=lambda c: None, network=lambda *_: None, **options)


def test_history_prevents_repeated_reviews_and_reopens(home):
    model = Fake()
    cycle(home, model)
    assert len(model.calls) == 2 and "Skeptical" in model.calls[1]
    with db(home) as c:
        original = latest(c, "thesis", "C19")
        assert original["status"] == "watching"
        sample(c, sha="b")  # Same field, another receipt.
    cycle(home, model)
    assert len(model.calls) == 2
    with db(home) as c:
        assert rows(c, ["digest"])[0]["decisions"] == {"C19": "reused"}
        sample(c, "decreased", "c")
    cycle(home, model)
    with db(home) as c:
        assert latest(c, "thesis", "C19")["status"] == "needs_evidence"
        assert latest(c, "thesis", "C19")["previous"] == original["id"]
        assert rows(c, ["digest"])[0]["decisions"] == {"C19": "conflict"}
        assert len(model.calls) == 2
        put(
            c,
            "fact",
            "C19/2025-Q2/direction",
            "Margin direction",
            "Increased",
            "verified",
            label="Quarter-over-quarter direction",
            lead="C19",
            edition="2025-Q2",
            semantic=digest("increased"),
            citations=[dict(value="increased")],
        )
        record(
            c,
            "C19",
            "2025-Q2",
            "Quarter-over-quarter change (basis points)",
            dict(status="verified", value=2),
            [dict(receipt_sha256="b" * 64, available_at_utc=stamp(), value=2)],
            utc(),
        )
    cycle(home, model)
    with db(home) as c:
        assert latest(c, "thesis", "C19")["status"] == "watching"
    assert len(model.calls) == 4


def test_interactive_cache_is_not_a_review(home):
    model = Fake()
    for q in [QUESTIONS["C19"], QUESTIONS["C19"].upper() + "  "]:
        cycle(home, model, text=q)
    assert len(model.calls) == 1
    with db(home) as c:
        assert not rows(c, ["thesis"])
    cycle(home, model)
    assert len(model.calls) == 3
    cycle(home, model, text="what changed today?")
    with db(home) as c:
        assert rows(c, ["answer"])[0]["status"] == "digest"


def test_daily_slot_and_lock(home):
    model = Fake()
    with exclusive(home), pytest.raises(RuntimeError):
        cycle(home, model)
    first = cycle(home, model, daily=True)
    assert cycle(home, model, daily=True) == first
    with db(home) as c:
        assert len(rows(c, ["job"])) == 1
        put(c, "settings", "policy", "Paused", policy={"paused": True})
    with pytest.raises(RuntimeError, match="paused"):
        cycle(home, model)


def test_untrusted_output_and_budget(home):
    model = Fake()
    model.wrong_id = True
    with db(home) as c:
        put(c, "settings", "policy", "Limit", policy={"calls": 2})
    for _ in range(4):
        cycle(home, model)
    assert len(model.calls) == 6
    with db(home) as c:
        assert not rows(c, ["thesis", "verdict"])
        assert rows(c, ["digest"])[0]["decisions"]["C19"] == "review_required"
        assert all(r["status"] == "failed" for r in rows(c, ["invocation"]))


def test_recover_after_interruption(home):
    with db(home) as c:
        put(c, "job", "stale", "Task", status="running")
        reserve(c, "retry", "Interrupted", [])
        assert not reserve(c, "retry", "Duplicate", [])
    cycle(home, Fake())
    with db(home) as c:
        assert latest(c, "job", "stale")["status"] == "interrupted"
        assert latest(c, "attempt", "retry")["status"] == "interrupted"
        assert reserve(c, "retry", "Retry", [])
        assert latest(c, "attempt", "retry")["number"] == 2


def test_as_of_history_and_integrity(home):
    with db(home) as c:
        a = put(c, "source", "one", "Archive", "original")
        first = latest(c, "source", "one")
        assert put(c, "source", "one", "Archive", "original") == a
        b = put(c, "source", "one", "Archive", "revised")
        assert b != a
        at = datetime.fromisoformat(first["available"])
        assert rows(c, ["source"], "original", at)[0]["id"] == a
        assert not rows(c, ["source"], "original")
        assert len(rows(c, ["source"], history=True)) == 2
        with pytest.raises(ValueError):
            rows(c, at=utc() + timedelta(days=2))
        with pytest.raises(ValueError):
            put(c, "source", "bad", "bad", parents=[-1])
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("DELETE FROM event")
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE event SET name='edited'")
    key = blob(home, b"input")
    (home / "objects" / key).write_bytes(b"edited")
    with pytest.raises(ValueError):
        blob(home, b"input")


def test_no_future_or_mismatched_citations(home):
    with db(home) as c:
        for when in [utc() + timedelta(days=1), utc()]:
            with pytest.raises(ValueError):
                record(
                    c,
                    "C19",
                    "2026-Q1",
                    "direction",
                    dict(value="A", status="verified"),
                    [dict(receipt_sha256="b" * 64, available_at_utc=stamp(when), value="B")],
                    utc(),
                )


def test_public_fetch_isolation(home):
    seen = []

    def offline(url, params, contact):
        seen.append((url, params))
        if "crossref" in url:
            return json.dumps(
                {
                    "message": {
                        "total-results": 2,
                        "items": [
                            {"DOI": "10.1/example", "title": ["Bank margins"]},
                            {"DOI": "javascript:alert(1)", "title": ["Unsafe"]},
                        ],
                    }
                }
            ).encode()
        raise ValueError("Unavailable")

    with db(home) as c:
        put(c, "watch", "hidden", "unknown private note", status="private")
        discover(c, home, lambda: True, offline)
        assert "unknown private" not in str(seen)
        assert latest(c, "coverage", "SEC")["status"] == "disabled"
        assert len(rows(c, ["source"])) == 1
        assert rows(c, ["source"])[0]["status"] == "unverified"
    for url in ("http://localhost", "https://user@host", "javascript:alert(1)"):
        assert not safe(url)
    for url in ("https://example.org", SEC + "CIK0000000001.json"):
        with pytest.raises(ValueError):
            request(url, {}, "")
    data = {
        "cik": "1",
        "name": "Example",
        "filings": {
            "recent": {
                "form": ["10-K"],
                "filingDate": ["2025-01-01"],
                "primaryDocument": ["report.htm"],
                "accessionNumber": ["0000000001-25-000001"],
            }
        },
    }
    assert parse("SEC 0000000001", json.dumps(data), "")[0][0][1].endswith("/report.htm")
    with pytest.raises(ValueError):
        parse("SEC 0000000002", json.dumps(data), "")


def test_api_boundaries(home):
    with db(home) as c:
        k = put(c, "invocation", "test", "test", request={"private": "hidden"}, response="secret")
    api = TestClient(create(home), base_url="http://127.0.0.1:8765/api/v1/")
    assert api.get("status", headers={"host": "other"}).status_code == 403
    assert api.get("status", headers={"origin": "https://other"}).status_code == 403
    assert api.post("cycles", json={}).status_code == 403
    api.headers.update({"x-research": "1"})
    assert api.put("settings", json={**DEFAULTS, "calls": 31}).status_code == 422
    assert api.post("watch", json={"type": "issuer", "text": "bad"}).status_code == 400
    assert api.get("records?kinds=unknown").status_code == 400
    assert "secret" not in api.get(f"records/{k}").text
    assert "hidden" not in api.get("records?kinds=invocation").text
    result = api.post("questions", json={"text": "Submit orders"})
    assert api.get(f"records/{result.json()}").json()["record"]["status"] == "blocked"
    assert api.put("settings", json={**DEFAULTS, "paused": True}).is_success
    assert api.post("cycles", json={}).status_code == 409


def test_import_is_idempotent_and_metadata_only(home):
    with db(home) as c:
        catalog(c)
        records = rows(c, history=True)
        catalog(c)
        assert records == rows(c, history=True)
        assert all(x["summary"] == "Reference only" for x in rows(c, ["report"]))
        assert rows(c, ["protocol"]) and rows(c, ["proposal"])


def test_followup_uses_current_fields_and_links_previous(home):
    fake = Fake()
    prior = cycle(home, fake, text="Show me bank margin data")
    assert not fake.calls
    answer = cycle(home, fake, text="What else could explain this?", reply_to=prior)
    with db(home) as c:
        item = rows(c, ["answer"])[0]
        assert item["id"] == answer
        assert prior in item["parents"]
    assert "Prior topic: Show me bank margin data" in fake.calls[0]
    with pytest.raises(RuntimeError):
        cycle(home, fake, text="What else could explain this?", reply_to=99999)


def test_model_outage_is_a_partial_digest(home):
    @contextmanager
    def missing(home):
        raise OSError("Unavailable")
        yield

    run(home, engine=missing, refresh=lambda c: None, network=lambda *_: None)
    with db(home) as c:
        assert not rows(c, ["thesis"])
        assert rows(c, ["digest"])[0]["decisions"]["C19"] == "incomplete"
        assert len(rows(c, ["invocation"])) == 1


def test_comparator_cannot_mix_episodes_or_bridge_a_gap():
    from buddy.discovery import publisher
    from buddy.validation import validate

    series = {
        "seriesID": "CUSR0000SA0L1E",
        "data": [
            dict(year="2025", period="M03", value="101.000"),
            dict(year="2025", period="M02", value="100.000"),
            dict(year="2025", period="M01", value="-"),
        ],
    }

    def check():
        body = json.dumps(dict(status="REQUEST_SUCCEEDED", Results={"series": [series]}))
        return list(publisher("BLS", body))

    change = check()[-1]
    assert change[3] == "1.0"
    fields = [
        dict(
            edition=change[1],
            label=k + " monthly change (%)",
            citations=[dict(value=change[3], **change[-1])],
        )
        for k in ("Core CPI", "Core goods", "Core services")
    ]
    assert validate("C29", fields) == "verified"
    fields[1]["citations"][0]["value"] = "2.0"
    assert validate("C29", fields) == "conflict"
    series["data"][1]["value"] = "-"
    with pytest.raises(ValueError):
        check()


def test_comparator_claims_in_both_series():
    from buddy.validation import validate

    fields = [
        dict(label=series + label, citations=[dict(value=n)])
        for series in ("Initial claims ", "Continuing claims ")
        for label, n in (("advance", 10), ("previous revised", 9), ("published weekly change", 1))
    ]
    assert validate("C26", fields) == "verified"
    fields[-1]["citations"][0]["value"] = -1
    assert validate("C26", fields) == "conflict"
    assert validate("C26", fields[:-1]) == "insufficient"


def test_offline_and_call_limit_no_unreviewed_thesis(home):
    model = Fake()
    with db(home) as c:
        put(c, "settings", "policy", "Offline", policy={"network": False, "calls": 1})
    run(home, engine=model.start, refresh=lambda c: None, network=lambda *_: pytest.fail("network"))
    with db(home) as c:
        assert rows(c, ["digest"])[0]["decisions"] == {"C19": "deferred"}
        assert not rows(c, ["thesis", "attempt"])
    assert not model.calls


def test_catalog_memory_against_no_history(home, tmp_path):
    # Same four reviewed questions, once with a persistent and once with a fresh journal.
    persistent, cold = Fake(), Fake()
    for i in range(4):
        cycle(home, persistent)
        new = tmp_path.resolve() / str(i)
        initialize(new)
        with db(new) as c, db(home) as original:
            put(c, "lead", "C19", "Margins", "Bank margins")
            for f in rows(original, ["fact"]):
                record(
                    c,
                    "C19",
                    f["edition"],
                    f["label"],
                    dict(status="verified", value=f["citations"][0]["value"]),
                    f["citations"],
                    utc(),
                )
        cycle(new, cold)
        with db(new) as c, db(home) as original:
            assert (
                latest(original, "thesis", "C19")["summary"]
                == latest(c, "thesis", "C19")["summary"]
            )
    assert (len(persistent.calls), len(cold.calls)) == (2, 8)


def test_daily_waits_for_busy_browser_and_deduplicates(home):
    from concurrent.futures import ThreadPoolExecutor
    from time import sleep

    fake = Fake()
    with ThreadPoolExecutor(max_workers=1) as executor:
        with exclusive(home):
            pending = executor.submit(cycle, home, fake, daily=True)
            sleep(0.1)
            assert not pending.done()
        assert pending.result(timeout=5) == cycle(home, fake, daily=True)
    assert len(fake.calls) == 2


def test_contact_only_reaches_filing_adapter(home):
    (home / "sec-contact").write_text("test@example.invalid")
    seen = []

    def fetch(url, params, contact):
        seen.append((url, contact))
        raise ValueError("Unavailable")

    with db(home) as c:
        discover(c, home, lambda: True, fetch)
    assert sum(bool(contact) for url, contact in seen) == 2
    assert all(bool(contact) == url.startswith(SEC) for url, contact in seen)


class Skeptic(Fake):
    def __init__(self, rejections):
        super().__init__()
        self.rejections = rejections

    def reason(self, req, seconds):
        response = super().reason(req, seconds)
        msg = response["choices"][0]["message"]
        draft = json.loads(msg["content"])
        if "decision" in draft and self.rejections:
            self.rejections -= 1
            draft.update(decision="revise", rationale="This draft assumes an unobserved trend.")
            msg["content"] = json.dumps(draft)
        return response


def test_review_veto_is_persistent_and_guides_revision(home):
    skeptic = Skeptic(1)
    cycle(home, skeptic)
    assert len(skeptic.calls) == 4
    assert "unobserved trend" in skeptic.calls[2]
    with db(home) as c:
        reviews = rows(c, ["review"])
        assert [r["status"] for r in reviews] == ["accept", "revise"]
        verdict = rows(c, ["verdict"])[0]
        assert {r["id"] for r in reviews} <= set(verdict["parents"])
        assert latest(c, "thesis", "C19")["status"] == "watching"


def test_exhausted_revisions_do_not_publish(home):
    skeptic = Skeptic(3)
    cycle(home, skeptic)
    with db(home) as c:
        assert len(skeptic.calls) == 6
        assert rows(c, ["verdict"])[0]["status"] == "withheld"
        assert rows(c, ["thesis"])[0]["status"] == "needs_evidence"
        assert rows(c, ["digest"])[0]["decisions"] == {"C19": "withheld"}
        assert rows(c, ["review"])[0]["status"] == "revise"
    cycle(home, skeptic)
    assert len(skeptic.calls) == 6


def test_distinct_weekly_changes_and_unsupported_inference():
    from types import SimpleNamespace

    from buddy.research import claims_problem
    from buddy.validation import claims_summary

    fields = [
        dict(
            id=1,
            label="Initial claims published weekly change (week ending 2025-01-11)",
            citations=[dict(value=-30)],
        ),
        dict(
            id=2,
            label="Continuing claims published weekly change (week ending 2025-01-04)",
            citations=[dict(value=40)],
        ),
    ]
    assert claims_summary(fields) == (
        "Initial claims fell by 30 in the week ending 2025-01-11. "
        "Continuing claims rose by 40 in the week ending 2025-01-04."
    )
    draft = SimpleNamespace(
        interpretation="This could signal stronger labor demand.", evidence_ids=[1, 2]
    )
    assert "demand" in claims_problem(draft, fields)
    draft.interpretation = "Duration and new applications could diverge."
    draft.evidence_ids = [2]
    assert "cited" in claims_problem(draft, fields)
    draft.evidence_ids = [1, 2]
    assert not claims_problem(draft, fields)


def test_claims_model_sees_directions_in_distinct_weeks():
    from buddy.model import evidence_packet

    fields = [
        dict(id=i, lead="C26", label=label, citations=[dict(value=n)])
        for i, label, n in [
            (1, "Initial claims advance", 500),
            (2, "Initial claims published weekly change", -3),
            (3, "Continuing claims published weekly change", 4),
        ]
    ]
    assert evidence_packet(fields) == [
        dict(id=2, observation="Initial claims decreased in the later week"),
        dict(id=3, observation="Continuing claims increased in the earlier week"),
    ]


def test_dol_not_visible_early_on_release_day(monkeypatch):
    from types import SimpleNamespace

    from buddy import discovery

    monkeypatch.setitem(__import__("sys").modules, "audit_ui_claims_vintages", SimpleNamespace())
    page = SimpleNamespace(extract_text=lambda: "(Eastern) Thursday, January 9, 2025")
    monkeypatch.setattr(discovery, "PdfReader", lambda file: SimpleNamespace(pages=[page]))
    monkeypatch.setattr(discovery, "utc", lambda: datetime.fromisoformat("2025-01-09T13:29:59Z"))
    with pytest.raises(ValueError, match="Future release"):
        list(discovery.publisher("DOL", b"document"))


def test_withheld_verdict_reopens_for_a_new_edition(home):
    reviewer = Skeptic(3)
    cycle(home, reviewer)
    with db(home) as c:
        prior = latest(c, "thesis", "C19")
        for label, value in [
            ("Quarter-over-quarter change (basis points)", -1),
            ("Quarter-over-quarter direction", "decreased"),
        ]:
            record(
                c,
                "C19",
                "2025-Q2",
                label,
                dict(status="verified", value=value),
                [dict(receipt_sha256="c" * 64, available_at_utc=stamp(), value=value)],
                utc(),
            )
    cycle(home, reviewer)
    with db(home) as c:
        new = latest(c, "thesis", "C19")
        assert new["previous"] == prior["id"]
        assert new["edition"] == "2025-Q2"
        assert new["status"] == "watching"
        assert "decreased" in new["observation"]
    assert len(reviewer.calls) == 8


def test_challenge_survives_reuse_and_restore_is_revision_bound(home):
    model = Fake()
    cycle(home, model)
    api = TestClient(create(home), base_url="http://127.0.0.1:8765/api/v1/")
    api.headers.update({"x-research": "1"})
    original = api.get("records?kinds=thesis").json()["items"][0]
    url = f"theses/{original['id']}/challenge"
    assert api.post(url, json={"reason": "    "}).status_code == 400
    note = {"reason": "Missing evidence for an asset composition change."}
    with exclusive(home):
        assert api.post(url, json=note).status_code == 409
    challenged = api.post(url, json=note).json()
    assert not api.get(f"records/{original['id']}").json()["current"]
    assert api.post(url, json=note).status_code == 409
    cycle(home, model)
    with db(home) as c:
        t = latest(c, "thesis", "C19")
        assert t["objection"] == note["reason"]
        assert t["id"] == challenged
        assert rows(c, ["digest"])[0]["decisions"]["C19"] == "challenged"
    restore = f"theses/{challenged}/restore"
    restored = api.post(restore, json={}).json()
    assert api.post(restore, json={}).status_code == 409
    cycle(home, model)
    with db(home) as c:
        current = latest(c, "thesis", "C19")
        assert current["status"] == "watching" and current["id"] == restored
        assert current["summary"] == original["summary"]
        assert current["previous"] == challenged
        sample(c, "decreased", "c")
    assert api.post(f"theses/{restored}/challenge", json=note).status_code == 409
    assert len(model.calls) == 2


def test_empty_cpi_archive_records_insufficient_and_continues(home):
    with db(home) as c:
        put(c, "lead", "C29", "Core CPI")
    cycle(home, Fake())
    with db(home) as c:
        assert rows(c, ["digest"])[0]["decisions"] == {"C19": "drafted", "C29": "insufficient"}
        assert not latest(c, "thesis", "C29")
