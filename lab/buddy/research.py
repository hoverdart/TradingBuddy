"""One bounded cycle shared by manual requests and launchd."""

import fcntl
import re
import time
from contextlib import ExitStack, contextmanager
from datetime import timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from .discovery import discover
from .evidence import TOPICS, releases
from .journal import (
    HOME,
    db,
    digest,
    finish,
    latest,
    put,
    recover,
    reserve,
    rows,
    settings,
    stamp,
    transaction,
    utc,
)
from .model import MODEL, invoke, local
from .validation import CHECKS, log_check, observation, validate

RULES = "research-review-4"
QUESTIONS = {
    "C26": "Why might new applications and continuing claims move differently? "
    "Consider how exits from benefits could affect the earlier continuing count "
    "independently of later new applications. Never make one series cause the other.",
    "C19": "How might a change in the mix of bank assets affect the reported industry "
    "margin even if margins within each asset category were unchanged? State an if clause.",
    "C29": "How might different weights on goods and services affect the aggregate monthly "
    "core CPI figure? Propose a conditional mechanism and check. Do not assume weights.",
}
TRIGGERS = {
    "C26": "New claims edition, disputed revision or evidence about overlapping announcements",
    "C19": "A new quarterly margin disclosure or resolution of conflicting FDIC statements",
    "C29": "New core CPI edition or a correction to a cited series",
}
RESTRICTED = re.compile(
    r"\b(returns?|backtest\w*|p[&/]?n?l|hit rates?|"
    r"performance|sharpe|profit\w*|win rates?|holdout|sell|buy|orders?)\b",
    re.I,
)

FORBIDDEN_OUTPUT = re.compile(
    r"\b(returns?|backtest\w*|p[&/]?n?l|hit rates?|"
    r"(?:strategy|indicator|portfolio|trading) performance|sharpe|buy|sell|orders?)\b",
    re.I,
)


def normalize(text):
    return " ".join(text.casefold().split())


def match(c, text):
    direct = re.findall(r"\bC\d+\b", text.upper())
    if direct:
        return direct
    keywords = {
        "C26": r"claims?|jobless|unemployment|dol\b",
        "C19": r"bank\w*|fdic|interest margin",
        "C29": r"cpi|inflation|consumer prices?",
    }
    hits = [k for k, words in keywords.items() if re.search(words, text, re.I)]
    if hits:
        return hits
    terms = set(re.findall(r"[a-z]{4,}", text.lower())) - {
        "when",
        "what",
        "about",
        "does",
        "have",
        "would",
        "with",
        "that",
        "from",
        "this",
        "into",
        "which",
        "than",
        "some",
        "research",
        "tell",
        "there",
    }
    ranks = sorted(
        (len(terms & set(re.findall(r"[a-z]+", x["summary"].lower()))), x["name"])
        for x in rows(c, ["lead"])
    )
    return [ranks[-1][1]] if ranks and ranks[-1][0] else []


def frame(c, lead):
    records = [x for x in rows(c, ["fact"]) if x["lead"] == lead]
    # Keep the most recent edition together. Historical disputes stay in memory.
    current = max((f["edition"] for f in records), default=None)
    fields = sorted([r for r in records if r["edition"] == current], key=lambda f: f["name"])
    coverage = latest(c, "coverage", lead)
    if coverage and coverage["status"] in ("blocked", "missing"):
        return [], "blocked"
    if any(r["status"] != "verified" for r in fields):
        return fields, "conflict"
    return fields, validate(lead, fields)


def key_for(lead, question, fields, status, manual=False):
    if manual:
        question = "interactive: " + question
    return digest(
        [RULES, lead, normalize(question), status, [(f["name"], f["semantic"]) for f in fields]]
    )


@contextmanager
def exclusive(home, wait_seconds=0):
    until = time.monotonic() + wait_seconds
    with (home / "worker.lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                remaining = until - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("Another research cycle is active") from exc
                time.sleep(min(0.5, remaining))
        yield


class Budget:
    def __init__(self, c, policy):
        self.c = c
        self.policy = policy
        self.deadline = time.monotonic() + policy["minutes"] * 60
        self.calls = 0
        self.docs = 0

    def alive(self):
        return time.monotonic() < self.deadline and not settings(self.c)["paused"]

    def room(self):
        return (
            self.alive()
            and self.calls < self.policy["calls"]
            and self.deadline - time.monotonic() > 4
        )


CLAIMS_RULE = (
    "Use both published weekly changes with their different reference weeks. "
    "Keep directions in the separate observation panel. Do not mention hiring, labor demand, "
    "labour demand, or job growth in the interpretation. These are unobserved. "
    "Use distinct reference weeks. Later applications cannot cause earlier observations. "
    "Include both published weekly change IDs in evidence_ids."
)


def claims_problem(draft, fields):
    needed = {f["id"] for f in fields if " published weekly change" in f["label"].lower()}
    if len(needed) != 2 or not needed.issubset(draft.evidence_ids):
        return "Both weekly changes must be cited."
    if re.search(
        r"\b(?:labou?r[- ]demand|demand for (?:workers|labou?r)|hiring|job growth)\b",
        draft.interpretation,
        re.I,
    ):
        return "Claims alone do not establish the direction of hiring or labor demand."
    return ""


def review_thesis(home, revision, reason=None):
    """Set aside or restore one immutable draft, only while its basis is current."""
    with exclusive(home), db(home) as c, transaction(c):
        old = next((r for r in rows(c, ["thesis"]) if r["id"] == revision), None)
        expected = "watching" if reason is not None else "challenged"
        if not old or old["status"] != expected:
            raise RuntimeError("This draft changed. Reopen it from Theses.")
        lead = old["name"]
        facts, status = frame(c, lead)
        key = key_for(lead, QUESTIONS[lead], facts, status)
        verdict = latest(c, "verdict", key)
        if status != "verified" or key != old["basis"] or not verdict or "draft" not in verdict:
            raise RuntimeError("The evidence changed. Run research before reviewing this draft.")
        if reason is not None and not reason.strip():
            raise ValueError("An objection needs a reason")
        label = "challenged" if reason is not None else "restored"
        note = put(
            c,
            "review",
            "objection/" + key,
            old["title"],
            reason or "Objection withdrawn.",
            label,
            lead=lead,
            parents=[revision, verdict["id"]],
        )
        return put(
            c,
            "thesis",
            lead,
            old["title"],
            verdict["summary"],
            "challenged" if reason else "watching",
            parents=[verdict["id"], note, *verdict["parents"]],
            basis=key,
            objection=reason,
            **verdict["draft"],
        )


def examine(c, lead, question, provider, budget, job, manual=False):
    fields, status = frame(c, lead)
    key = key_for(lead, question, fields, status, manual)
    check = log_check(c, lead, fields, status)
    parents = [check, *(f["id"] for f in fields)]
    title = TOPICS.get(lead, lead)
    old = latest(c, "thesis", lead)
    if (
        old
        and not manual
        and (old.get("basis") != key or status != "verified")
        and old["status"] not in ("archived", "needs_evidence")
    ):
        put(
            c,
            "thesis",
            lead,
            title,
            "Evidence or review rules changed. Recheck the prior interpretation.",
            "needs_evidence",
            parents=[old["id"], *parents],
            basis=key,
        )
    cached = latest(c, "verdict", key)
    if cached and cached["status"] == "withheld":
        return cached, "withheld"
    if cached and status == "verified":
        objection = latest(c, "review", "objection/" + key)
        if not manual and objection and objection["status"] == "challenged":
            if not old or old["status"] != "challenged" or old.get("basis") != key:
                put(
                    c,
                    "thesis",
                    lead,
                    title,
                    cached["summary"],
                    "challenged",
                    parents=[
                        cached["id"],
                        objection["id"],
                        check,
                        *cached["draft"]["evidence_ids"],
                    ],
                    basis=key,
                    objection=objection["summary"],
                    **cached["draft"],
                )
            return cached, "challenged"
        if not manual and (
            not old
            or old["status"] == "needs_evidence"
            or (old["status"] == "watching" and check not in old["parents"])
        ):
            put(
                c,
                "thesis",
                lead,
                title,
                cached["summary"],
                "watching",
                parents=[cached["id"], check, *cached["draft"]["evidence_ids"]],
                basis=key,
                **cached["draft"],
            )
        return cached, "reused"
    trigger = TRIGGERS.get(lead, "A verified source and a precise comparator")
    if status != "verified":
        put(
            c,
            "verdict",
            key,
            title,
            "No eligible agreement for this question. Reopen on " + trigger.lower() + ".",
            status,
            lead=lead,
            parents=parents,
            reopen=trigger,
        )
        return latest(c, "verdict", key), status
    if not budget.room() or (not manual and budget.calls + 2 > budget.policy["calls"]):
        return None, "deferred"
    attempt = reserve(c, key, title, parents)
    if not attempt:
        return None, "review_required"
    put(
        c,
        "hypothesis",
        key,
        title,
        question,
        "draft",
        lead=lead,
        parents=parents,
        comparator=CHECKS[lead],
        reopen=trigger,
    )
    draft = None
    reviews = []
    feedback = ""
    instructions = ""
    if lead == "C26":
        wanted = [f["id"] for f in fields if " published weekly change" in f["label"].lower()]
        instructions = CLAIMS_RULE + f" Required citations {wanted}. "
    reason = "budget"
    for i in range(budget.policy["rounds"]):
        if not budget.room():
            break
        budget.calls += 1
        try:
            draft = invoke(
                c,
                provider,
                f"{job}/{attempt}/{i}",
                "Researcher. " + instructions + feedback,
                question,
                fields,
                min(90, budget.deadline - time.monotonic()),
            )
            if any(
                FORBIDDEN_OUTPUT.search(v)
                for v in draft.model_dump().values()
                if isinstance(v, str)
            ):
                raise ValueError("Restricted interpretation")
            issue = claims_problem(draft, fields) if lead == "C26" else ""
            if issue:
                feedback = " Revise. " + issue
                reviews.append(
                    put(
                        c,
                        "review",
                        f"{attempt}/{i}",
                        title,
                        issue,
                        "revise",
                        parents=[attempt, check],
                    )
                )
                draft = None
                reason = "revise"
                continue
            if not manual:
                if not budget.room():
                    raise TimeoutError("Review deferred")
                budget.calls += 1
                critique = invoke(
                    c,
                    provider,
                    f"{job}/{attempt}/{i}-review",
                    "Skeptical reviewer. Separate unsupported facts from testable hypotheses. "
                    + instructions,
                    question + "\nProposal: " + draft.model_dump_json(),
                    fields,
                    min(90, budget.deadline - time.monotonic()),
                    review=True,
                )
                if any(
                    FORBIDDEN_OUTPUT.search(v)
                    for v in critique.model_dump().values()
                    if isinstance(v, str)
                ):
                    raise ValueError("Restricted review")
                reviews.append(
                    put(
                        c,
                        "review",
                        f"{attempt}/{i}",
                        title,
                        critique.rationale,
                        critique.decision,
                        parents=[attempt, check, *critique.evidence_ids],
                    )
                )
                if critique.decision == "revise":
                    feedback = " Prior proposal rejected. " + critique.rationale
                    reason = "revise"
                    draft = None
                    continue
                draft = draft.model_copy(
                    update=dict(
                        alternative=critique.alternative,
                        invalidate_if=critique.invalidate_if,
                        investigate=critique.investigate,
                        evidence_ids=sorted(set(draft.evidence_ids + critique.evidence_ids)),
                    )
                )
            break
        except Exception as exc:
            reason = type(exc).__name__
            feedback = (
                f" Retry {i + 1}. Output only complete sentences without digits or dates. "
                "Use only supplied field IDs. Do not repeat observations verbatim."
            )
            draft = None
            if provider.failed:
                break
    with transaction(c):
        if draft is None and reason == "revise" and reviews and budget.alive():
            # Repeated semantic objections are evidence. A process failure is retryable.
            last = next(r for r in rows(c, ["review"]) if r["id"] == reviews[-1])
            verdict = put(
                c,
                "verdict",
                key,
                title,
                last["summary"],
                "withheld",
                parents=[attempt, check, *reviews],
                lead=lead,
                reopen=trigger,
                observation=observation(lead, fields),
                edition=fields[0]["edition"],
            )
            if not manual:
                put(
                    c,
                    "thesis",
                    lead,
                    title,
                    "Review withheld this draft. " + last["summary"],
                    "needs_evidence",
                    parents=[verdict, check],
                    basis=key,
                    lead=lead,
                    observation=observation(lead, fields),
                    edition=fields[0]["edition"],
                    reopen=trigger,
                )
            finish(c, key, attempt, "complete", verdict)
            return latest(c, "verdict", key), "withheld"
        if draft is None or not budget.alive():
            failure = put(
                c,
                "review",
                str(attempt),
                title,
                "Draft unavailable · " + reason,
                "incomplete",
                parents=[attempt, *reviews],
            )
            finish(c, key, attempt, "failed", failure)
            return None, "incomplete"
        detail = draft.model_dump(exclude={"interpretation"})
        detail.update(
            observation=observation(lead, fields),
            edition=fields[0]["edition"],
            reopen=trigger,
            horizon="Until the next release or correction",
            lead=lead,
        )
        verdict = put(
            c,
            "verdict",
            key,
            title,
            draft.interpretation,
            "draft",
            parents=[attempt, check, *reviews, *draft.evidence_ids],
            draft=detail,
            reopen=trigger,
            lead=lead,
        )
        if not manual:
            put(
                c,
                "thesis",
                lead,
                title,
                draft.interpretation,
                "watching",
                parents=[verdict, check, *draft.evidence_ids],
                basis=key,
                **detail,
            )
        finish(c, key, attempt, "complete", verdict)
    return latest(c, "verdict", key), "drafted"


def ask(c, text, job, budget, model, reply_to=None):
    if RESTRICTED.search(text):
        return put(
            c,
            "answer",
            job,
            "Outside research scope",
            "This workspace handles source research only.",
            "blocked",
        )
    context = []
    question = text
    if reply_to:
        prior = next(
            (
                r
                for r in rows(c, ["answer", "thesis"], history=True)
                if r["id"] == reply_to and r.get("lead") in TOPICS
            ),
            None,
        )
        if not prior:
            raise RuntimeError("Select an answer or thesis with verified sources")
        context.append(reply_to)
        keys = [prior["lead"]]
        question = (
            f"Follow-up on {keys[0]}. Prior topic: {prior['title']}. "
            f"Tentative note (unverified): {prior['summary'][:650]}. "
            f"Use only the current fields. Question: {text}"
        )
    else:
        keys = match(c, text)
    if not keys and re.search(r"changed|new today|learned|digest|blocked", text, re.I):
        briefs = rows(c, ["digest"])[:1]
        if briefs:
            return put(
                c, "answer", job, text, briefs[0]["summary"], "digest", parents=[briefs[0]["id"]]
            )
    put(
        c,
        "question",
        digest(normalize(question)),
        text,
        "User question",
        "open",
        leads=keys,
        parents=context,
    )
    if len(keys) != 1 or keys[0] not in TOPICS:
        related = [
            r
            for r in rows(c, ["lead", "source"], text)
            if r["name"] in keys or r["kind"] == "source"
        ][:5]
        return put(
            c,
            "answer",
            job,
            text,
            "Select a specific research lead or inspect the related references. "
            "No verified interpretation is available for this scope.",
            "insufficient",
            parents=[r["id"] for r in related],
        )
    key = keys[0]
    fields, status = frame(c, key)
    years = re.findall(r"\b(?:19|20)\d{2}\b", text)
    if years and (not fields or any(y != fields[0]["edition"][:4] for y in years)):
        return put(
            c,
            "answer",
            job,
            text,
            "This review covers the latest edition only. Inspect historical fields in Sources.",
            "insufficient",
            parents=context,
        )
    if status == "verified" and re.search(
        r"\b(values?|figures?|numbers?|levels?|how many|observations?|data|show me)\b",
        text,
        re.I,
    ):
        check = log_check(c, key, fields, status)
        return put(
            c,
            "answer",
            job,
            text,
            "Latest verified edition "
            + fields[0]["edition"]
            + ". "
            + ". ".join(f["summary"] for f in fields),
            "verified",
            lead=key,
            parents=[*context, check, *(f["id"] for f in fields)],
        )
    answer, result = examine(c, key, question, model, budget, job, True)
    if not answer:
        return put(c, "answer", job, text, "No usable draft. Check the review log.", result)
    return put(
        c,
        "answer",
        job,
        text,
        answer["summary"],
        result,
        parents=[*context, answer["id"], *answer.get("draft", {}).get("evidence_ids", [])],
        **answer.get("draft", {}),
    )


def triage(c, budget):
    # One review per distinct publication, even when both paper indexes list it.
    # Prioritize records matching standing private questions before general discovery.
    watched = rows(c, ["watch"])
    terms = {
        w
        for r in watched
        if r["status"] in ("private", "public")
        for w in normalize(r["title"]).split()
        if len(w) > 3
    }

    def rank(item):
        words = set(normalize(item["title"]).split())
        return (len(words & terms), item["id"])

    for item in sorted(rows(c, ["source"]), key=rank, reverse=True):
        if budget.docs >= budget.policy["documents"] or not budget.alive():
            break
        key = digest([item["url"].casefold(), normalize(item["title"])])
        if latest(c, "review", key):
            continue
        related = match(c, item["title"])
        budget.docs += 1
        put(
            c,
            "review",
            key,
            item["title"],
            "Check original methods, rights and scope before relying on this source.",
            "unverified",
            parents=[item["id"]],
            related=related,
        )
        if related:
            lead = latest(c, "lead", related[0])
            if lead:
                put(
                    c,
                    "hypothesis",
                    key,
                    item["title"],
                    f"Does this source challenge the assumptions behind {lead['name']}? "
                    "Check the population, comparator and time window.",
                    "candidate",
                    parents=[item["id"], lead["id"]],
                    lead=lead["name"],
                    reopen="Review of the original text",
                )


class Session:
    """Load a model only after a new, eligible attempt has actually been reserved."""

    def __init__(self, stack, engine, home):
        self.stack, self.engine, self.home = stack, engine, home
        self.provider = None
        self.failed = False

    def reason(self, request, seconds):
        if self.failed:
            raise RuntimeError("Model unavailable")
        if self.provider is None:
            self.failed = True
            self.provider = self.stack.enter_context(self.engine(self.home))
            self.failed = False
        return self.provider.reason(request, seconds)


def run(
    home=HOME,
    text=None,
    daily=False,
    engine=local,
    refresh=releases,
    network=discover,
    reply_to=None,
):
    with exclusive(home, 300 if daily else 0), db(home) as c, ExitStack() as stack:
        provider = Session(stack, engine, home)
        recover(c)
        policy = settings(c)
        if policy["paused"]:
            raise RuntimeError("Research is paused")
        # Name by the most recent scheduled slot, including wake-ups after midnight.
        pacific = utc().astimezone(ZoneInfo("America/Los_Angeles"))
        slot = "daily-" + str((pacific - timedelta(hours=16)).date())
        if daily:
            prior = latest(c, "digest", slot)
            if prior:
                return prior["id"]
        job = uuid4().hex
        title = "Question" if text else "Daily research" if daily else "Manual research"
        start = put(c, "job", job, title, stamp(), "running")
        budget = Budget(c, policy)
        result = None
        state = "complete"
        try:
            if text:
                result = ask(c, text, job, budget, provider, reply_to)
                state = latest(c, "answer", job)["status"]
            else:
                refresh(c)
                if policy["network"]:
                    network(c, home, budget.alive)
                triage(c, budget)
                decisions = {}
                for key in TOPICS:
                    if latest(c, "lead", key):
                        _, decisions[key] = examine(c, key, QUESTIONS[key], provider, budget, job)
                gaps = [
                    r["title"]
                    for r in rows(c, ["coverage"])
                    if r["status"] in ("disabled", "blocked", "missing")
                ]
                if (
                    not policy["network"]
                    or not decisions
                    or gaps
                    or not budget.alive()
                    or any(v not in ("drafted", "reused") for v in decisions.values())
                ):
                    state = "partial"
                changes = [
                    r for r in rows(c, ["fact", "thesis", "source", "review"]) if r["id"] > start
                ]
                summary = " · ".join(
                    TOPICS[k] + " " + v.replace("_", " ") for k, v in decisions.items()
                )
                notes = [
                    thesis["observation"]
                    for lead, result_state in decisions.items()
                    if result_state in ("drafted", "withheld", "challenged")
                    and (thesis := latest(c, "thesis", lead))
                    and thesis["id"] > start
                    and "observation" in thesis
                ]
                if notes:
                    summary += ". " + " ".join(notes)
                if not policy["network"]:
                    summary += " · Public discovery off"
                elif decisions and all(v == "reused" for v in decisions.values()):
                    refs = sum(r["kind"] == "source" for r in changes)
                    summary = f"No change to thesis evidence. {refs} new or revised references."
                result = put(
                    c,
                    "digest",
                    slot if daily else job,
                    title,
                    summary or "No matching questions",
                    state,
                    parents=[r["id"] for r in changes + rows(c, ["thesis"])],
                    decisions=decisions,
                    gaps=gaps,
                    documents=budget.docs,
                    calls=budget.calls,
                    online=policy["network"],
                )
            return result
        except BaseException as exc:
            state = "failed"
            put(c, "review", job, title, type(exc).__name__, "incomplete")
            raise
        finally:
            put(
                c,
                "job",
                job,
                title,
                f"{budget.calls} model calls · {budget.docs} sources reviewed",
                state,
                parents=[start] + ([result] if result else []),
                model=MODEL,
            )
