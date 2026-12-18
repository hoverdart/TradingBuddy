"""Import reviewed identities and verify dated fields, never a market observation."""

import json
import sys
from datetime import date, datetime
from pathlib import Path

from tradingbuddy.research.experiment_catalog import build_catalog

from .journal import digest, latest, put, stamp, transaction, utc

REPO = Path(__file__).resolve().parents[2]
FORWARD = Path.home() / "Library/Application Support/TradingBuddy-forward"
TOPICS = {"C26": "Jobless claims", "C29": "Core CPI", "C19": "Bank margins"}


def catalog(c, repo=REPO):
    # An absent archive intentionally excludes all private experiments.
    none = repo / ".research-metadata-only"
    if none.exists() or none.is_symlink():
        raise ValueError("Expected absent archive")
    data = build_catalog(repo, none)
    with transaction(c):
        for r in data["leads"]:
            key = r["lead_id"]
            put(
                c,
                "lead",
                key,
                key + " · " + TOPICS.get(key, "Research lead"),
                r["claim"],
                "candidate",
                url=r["source_url"],
            )
        for r in data["proposals"]:
            put(
                c,
                "proposal",
                r["proposal_id"],
                r["proposal_id"],
                r["kind"],
                "draft",
                lead=r["lead_id"],
                sha=r["sha256"],
            )
        for r in data["registrations"]:
            k = r["registration_id"]
            put(
                c,
                "protocol",
                k,
                k,
                "Registration metadata only",
                r["repository_binding_status"],
                sha=r["protocol"]["sha256"],
            )
        for r in data["reports"]:
            # Do not import legacy findings, scores, or report text.
            put(
                c,
                "report",
                r["path"],
                Path(r["path"]).stem,
                "Reference only",
                "catalogued",
                sha=r["sha256"],
            )
    return data["summary"]


def record(c, lead, edition, label, claim, evidence, cutoff):
    for e in evidence:
        if datetime.fromisoformat(e["available_at_utc"]) > cutoff or not e["receipt_sha256"]:
            raise ValueError("Missing or future source")
    if not evidence:
        return 0
    status = "conflict" if claim["status"] == "conflict" else "verified"
    if status == "verified" and (
        claim["value"] is None or any(str(e["value"]) != str(claim["value"]) for e in evidence)
    ):
        raise ValueError("Field mismatch")
    prior = latest(c, "fact", f"{lead}/{edition}/{label}")
    if prior:
        evidence.extend(e for e in prior["citations"] if e not in evidence)
        if len({str(e["value"]) for e in evidence}) > 1 or prior["status"] == "conflict":
            status = "conflict"
    text = label + " · " + (str(claim["value"]) if status == "verified" else "Sources disagree")
    put(
        c,
        "fact",
        f"{lead}/{edition}/{label}",
        f"{TOPICS[lead]} · {edition}",
        text,
        status,
        lead=lead,
        edition=edition,
        label=label,
        citations=evidence,
        semantic=digest([status, text]),
    )

    return 1


def releases(c, root=FORWARD):
    scripts = str(REPO / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import verify_release_claim as v

    t = utc()

    def count_record(*args):
        nonlocal count
        count += record(*args)

    def fdic():
        proposal = json.loads(
            (REPO / "research/proposals/c19-fdic-margin-opening-v1.json").read_bytes()
        )
        for item in proposal["editions"]:
            edition = f"{item['year']}-Q{item['quarter']}"
            report = v.fdic.registered_report(root, edition, t)
            for field, label in v.fdic.FIELDS.items():
                count_record(c, "C19", edition, label, *v.fdic_claim(report, field), t)

    def cpi():
        for edition in v.cpi.EDITIONS:
            report = v.cpi.report(root, edition, t)
            for series, label in v.cpi.SERIES.items():
                field = "monthly_change_percent"
                count_record(
                    c,
                    "C29",
                    edition,
                    label + " monthly change (%)",
                    *v.cpi_claim(report, series, edition, field),
                    t,
                )

    def dol():
        job = v.jobless
        archive = root / job.ARCHIVE
        history = "tmpvbebmo68"
        registered = job.verify_history(archive, history, t)
        for day in (*job.HISTORICAL_DATES, *job.PILOT_DATES):
            if day in job.HISTORICAL_DATES:
                if registered["status"] != "verified":
                    continue
                items = [
                    (
                        history,
                        registered["editions"][job.HISTORICAL_DATES.index(day)],
                        registered,
                        str(day),
                    )
                ]
            else:
                items = [
                    (k, x, x, "dated-pdf")
                    for k, x in job.scheduled_attempts(archive, day, t).items()
                    if x["status"] == "verified"
                ]
            for series in v.JOBLESS_SERIES:
                for field in v.JOBLESS_FIELDS:
                    citations = []
                    for key, row, receipt, file in items:
                        fact = row[series]
                        if fact[field] is None:
                            continue
                        week = date.fromisoformat(fact["week_ending"])
                        if field.startswith("previous"):
                            week -= job.WEEK
                        citations.append(
                            dict(
                                citation_id=f"{day}/{key}#{series}/{field}",
                                week_ending=str(week),
                                value=fact[field],
                                receipt_sha256=receipt["receipt_sha256"][file],
                                available_at_utc=receipt["available_at_utc"],
                                source_urls={"dol": job.dated_pdf(day)},
                            )
                        )
                    if not citations:
                        continue
                    pairs = {(e["week_ending"], e["value"]) for e in citations}
                    week, value = next(iter(pairs)) if len(pairs) == 1 else ("disputed", None)
                    label = f"{series} {field} (week ending {week})".replace("_", " ").capitalize()
                    count_record(
                        c,
                        "C26",
                        str(day),
                        label,
                        dict(value=value, status="conflict" if len(pairs) > 1 else "verified"),
                        citations,
                        t,
                    )

    for lead, load in (("C26", dol), ("C19", fdic), ("C29", cpi)):
        try:
            with transaction(c):
                count = 0
                load()
                put(
                    c,
                    "coverage",
                    lead,
                    TOPICS[lead],
                    f"{count} archived fields · registered editions only",
                    "archived" if count else "missing",
                    checked=stamp(t),
                )
        except Exception as exc:
            put(
                c,
                "coverage",
                lead,
                TOPICS[lead],
                f"Archive verification unavailable ({type(exc).__name__})",
                "blocked",
                checked=stamp(t),
            )
